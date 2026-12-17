"""
Сервис-мост Microsoft Visio 2024 для Windows VM (winapps).

Принимает по HTTP уже рассчитанную спецификацию блок-схемы по ГОСТ 19.701-90
и строит её через COM-интерфейс Visio (pywin32).

Установка внутри Windows VM (PowerShell / cmd):
    pip install pywin32 fastapi uvicorn pydantic

Запуск внутри Windows VM:
    uvicorn vis_win_bridge:app --host 0.0.0.0 --port 8001

Особенности (скопированы с win_word_bridge.py):
1. FastAPI выполняет sync-эндпоинты в пуле потоков: без pythoncom.CoInitialize()
   pywin32 падает с ошибкой "CoInitialize has not been called".
2. Visio.Application не потокобезопасен при параллельных вызовах — threading.Lock()
   гарантирует очередь запросов.
3. Все COM-объекты (app, doc, page, shape) закрываются в строгом finally.
4. Поддерживаются два режима работы:
   - /build_and_export   — JSON + base64 туда-обратно (автономный).
   - /build_and_export_path — построение по UNC-путям внутри VM.
5. PDF-экспорт выполняется каскадно: сначала ExportAsFixedFormat,
   при неудаче — page.Export, с проверками os.path.exists.
"""

from __future__ import annotations

import base64
import glob
import os
import tempfile
import threading
from pathlib import Path
from typing import List, Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

try:
    import pythoncom
    import win32com.client as win32
except ImportError as exc:  # pragma: no cover - импортируется только на Windows
    pythoncom = None
    win32 = None
    _IMPORT_ERR = exc
else:
    _IMPORT_ERR = None

# Константы Visio (определены литералами, чтобы не зависеть от gencache).
VIS_OPEN_RO = 2
VIS_OPEN_HIDDEN = 64
VIS_OPEN_DOCKED = 4
VIS_FIXED_FORMAT_PDF = 1
VIS_DOC_EX_INTENT_PRINT = 1
VIS_PRINT_ALL = 0  # вариант A каскада экспорта

app = FastAPI(title="WinApps Microsoft Visio Bridge", version="0.1.0")
_visio_lock = threading.Lock()


class PageSpec(BaseModel):
    width_in: float
    height_in: float
    format: str = "a4"
    orientation: str = "portrait"


class NodeSpec(BaseModel):
    id: str
    kind: str
    text: str = ""
    x_in: float
    y_in: float
    w_in: float
    h_in: float


class PointIn(BaseModel):
    """Точка в координатах Visio (дюймы, начало — левый нижний угол страницы)."""

    x_in: float
    y_in: float


class EdgeSpec(BaseModel):
    source: str
    target: str
    label: str = ""
    style: str = "solid"  # "solid" | "dashed"
    two_way: bool = False
    #: Явный маршрут линии. Если задан, коннектор не используется: рисуются
    #: отдельные отрезки по точкам, стрелка ставится на последнем.
    path: List[PointIn] = Field(default_factory=list)
    #: Центр подписи (белая подложка поверх линии). None — подпись не рисуется.
    label_x_in: Optional[float] = None
    label_y_in: Optional[float] = None
    label_w_in: float = 0.34
    label_h_in: float = 0.16
    #: Ставить ли стрелку на конце маршрута (для слияний — False).
    arrow: bool = True


class SpecIn(BaseModel):
    page: PageSpec
    font_size_pt: int = Field(default=12, ge=4, le=72)
    #: Гарнитура; None — оставить шрифт Visio по умолчанию.
    font_name: Optional[str] = None
    nodes: List[NodeSpec]
    edges: List[EdgeSpec]


class SpecInPath(BaseModel):
    vsdx_win_path: str
    pdf_win_path: str
    spec: SpecIn


class ExportProbeJob(BaseModel):
    pdf_win_path: str


# Допустимые виды блоков (ГОСТ 19.701-90 в терминах flowchart).
_KINDS = {
    "terminator",
    "process",
    "decision",
    "data",
    "predefined_process",
    "document",
    "preparation",
    "manual_input",
    "manual_operation",
    "display",
    "onpage_connector",
    "comment",
}

# Имена встроенных мастеров для разных локализаций Visio.
_BUILTIN_MASTER_NAMES = {
    "terminator": ["Start/End", "Начало/окончание"],
    "process": ["Process", "Процесс"],
    "decision": ["Decision", "Решение"],
    "data": ["Data", "Данные"],
    "predefined_process": ["Subprocess", "Подпроцесс"],
    "document": ["Document", "Документ"],
    "onpage_connector": ["On-page reference", "Ссылка на текущую странице"],
}


class _BuildError(Exception):
    """Ошибка построения/экспорта с сохранением накопленных предупреждений."""

    def __init__(self, message: str, warnings: Optional[List[str]] = None):
        super().__init__(message)
        self.message = message
        self.warnings = warnings or []


def _check_pywin32():
    """Проверяет, что код выполняется внутри Windows VM с pywin32."""
    if win32 is None or pythoncom is None:
        raise RuntimeError(
            f"pywin32 не установлен (этот скрипт должен работать внутри Windows VM): {_IMPORT_ERR}"
        )


def _create_visio_app():
    """Создаёт невидимый экземпляр Visio.Application."""
    _check_pywin32()
    app = win32.DispatchEx("Visio.Application")
    app.Visible = False
    # Подавляем любые диалоги Visio (аналог DisplayAlerts = False).
    app.AlertResponse = 1
    return app


def _stencil_search_paths() -> List[str]:
    """Возвращает возможные папки со встроенными стенсилами Visio."""
    candidates = []
    for env in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432"):
        root = os.environ.get(env)
        if not root:
            continue
        candidates.append(os.path.join(root, r"Microsoft Office\root\Office16\Visio Content"))
        candidates.append(os.path.join(root, r"Microsoft Office\Office16\Visio Content"))
    return candidates


def _find_basic_flowchart_stencil() -> Optional[str]:
    """Ищет файл встроенного стенсила блок-схем на диске VM."""
    patterns = [
        "BASFLO*.VSSX",
        "basic*.vssx",
        "Basic*.vssx",
        "*блок-схем*.vssx",
        "*основные*.vssx",
    ]
    for folder in _stencil_search_paths():
        if not os.path.isdir(folder):
            continue
        for pattern in patterns:
            hits = glob.glob(os.path.join(folder, pattern))
            for hit in hits:
                if os.path.isfile(hit):
                    return hit
    return None


def _open_basic_flowchart_stencil(app) -> tuple:
    """
    Открывает встроенный стенсил «Basic Flowchart Shapes» (только для чтения, скрытый).

    Возвращает (stencil_document, used_path, warnings).
    """
    warnings: List[str] = []
    stencil = None
    used_path = "BASFLO_M.VSSX"

    # Попытка 1: Visio сама найдёт стенсил по поисковому пути по короткому имени.
    try:
        stencil = app.Documents.OpenEx("BASFLO_M.VSSX", VIS_OPEN_RO + VIS_OPEN_HIDDEN)
        return stencil, used_path, warnings
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"Не удалось открыть BASFLO_M.VSSX через OpenEx: {exc}")

    # Попытка 2: поиск файла на диске с учётом локализации.
    file_path = _find_basic_flowchart_stencil()
    if file_path:
        try:
            stencil = app.Documents.OpenEx(file_path, VIS_OPEN_RO + VIS_OPEN_HIDDEN)
            return stencil, file_path, warnings
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"Не удалось открыть найденный стенсил {file_path}: {exc}")

    warnings.append("Встроенный стенсил блок-схем не найден; будет использована программная отрисовка.")
    return None, "", warnings


def _find_builtin_master(stencil, kind: str):
    """Ищет мастер в открытом стенсиле по списку локализованных имён."""
    if stencil is None:
        return None
    names = _BUILTIN_MASTER_NAMES.get(kind, [])
    for name in names:
        try:
            return stencil.Masters.Item(name)
        except Exception:  # noqa: BLE001
            continue
    return None


def _apply_font(shape, font_name: Optional[str]) -> None:
    """Ставит гарнитуру (по умолчанию Visio берёт свою)."""
    if not font_name:
        return
    try:
        shape.CellsU("Char.Font").FormulaU = f'FONT("{font_name}")'
    except Exception:  # noqa: BLE001
        # Второй способ: через набор символов.
        shape.Characters.CharProps(7, 4)  # visCharacterFont
        shape.Characters.Font = font_name


def _set_text_and_font(shape, text: str, font_size_pt: int, font_name: Optional[str] = None):
    """Устанавливает текст и размер шрифта фигуры."""
    shape.Text = text
    shape.CellsU("Char.Size").FormulaU = f"{font_size_pt} pt"
    _apply_font(shape, font_name)


def _draw_polyline_or_fallback(page, points: List[tuple], text: str, font_size_pt: int, warnings: List[str], warning_msg: str, font_name: Optional[str] = None):
    """
    Рисует замкнутую полилинию по точкам; при ошибке — прямоугольник.

    points: список (x, y), замкнутый повтором первой точки.
    """
    shape = None
    try:
        flat = tuple(coord for pt in points for coord in pt)
        shape = page.DrawPolyline(flat, 0)
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"{warning_msg}: {exc}")
        if points:
            xs = [p[0] for p in points]
            ys = [p[1] for p in points]
            shape = page.DrawRectangle(min(xs), min(ys), max(xs), max(ys))
    if shape is not None:
        _set_text_and_font(shape, text, font_size_pt, font_name)
    return shape


def _draw_path(page, points, edge: "EdgeSpec", warnings: List[str]) -> None:
    """
    Рисует маршрут ребра по явным точкам отдельными отрезками.

    Отрезки, а не один DrawPolyline: у полилинии Visio может замкнуть контур и
    добавить лишний сегмент, а направление стрелки зависит от порядка точек.
    """
    if len(points) < 2:
        warnings.append(f"Пустой маршрут ребра {edge.source}->{edge.target}")
        return

    last_idx = len(points) - 2
    for idx in range(len(points) - 1):
        x1, y1 = points[idx]
        x2, y2 = points[idx + 1]
        if abs(x1 - x2) < 1e-9 and abs(y1 - y2) < 1e-9:
            continue
        try:
            seg = page.DrawLine(x1, y1, x2, y2)
        except Exception as exc:  # noqa: BLE001
            warnings.append(
                f"Не удалось нарисовать сегмент {edge.source}->{edge.target}: {exc}"
            )
            continue
        try:
            seg.CellsU("LineWeight").FormulaU = "1 pt"
            if edge.style == "dashed":
                seg.CellsU("LinePattern").ResultIU = 2
            if idx == last_idx and edge.arrow:
                seg.CellsU("EndArrow").ResultIU = 4
                seg.CellsU("EndArrowSize").ResultIU = 2
            if idx == 0 and edge.two_way:
                seg.CellsU("BeginArrow").ResultIU = 4
                seg.CellsU("BeginArrowSize").ResultIU = 2
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"Не удалось настроить сегмент ребра: {exc}")


def _draw_edge_label(page, edge: "EdgeSpec", font_size_pt: int, warnings: List[str],
                     font_name: Optional[str] = None) -> None:
    """
    Подпись ребра на белой подложке.

    Подпись рисуется отдельной фигурой поверх линий, поэтому линия «рвётся»
    под текстом — так и должно быть по ГОСТ, и это единственный способ
    избежать перечёркнутого «да»/«нет» (текст коннектора Visio ложится ровно
    на ось линии и просвечивает сквозь буквы).
    """
    if edge.label_x_in is None or edge.label_y_in is None:
        return

    w = max(edge.label_w_in, 0.1)
    h = max(edge.label_h_in, 0.06)
    x1 = edge.label_x_in - w / 2.0
    y1 = edge.label_y_in - h / 2.0
    try:
        box = page.DrawRectangle(x1, y1, x1 + w, y1 + h)
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"Не удалось поставить подпись {edge.label!r}: {exc}")
        return

    try:
        box.CellsU("LinePattern").ResultIU = 0
        box.CellsU("FillPattern").ResultIU = 1
        box.CellsU("FillForegnd").ResultIU = 1
        for margin in ("LeftMargin", "RightMargin", "TopMargin", "BottomMargin"):
            box.CellsU(margin).FormulaU = "0 pt"
        box.CellsU("Char.Size").FormulaU = f"{max(7, font_size_pt - 2)} pt"
        _apply_font(box, font_name)
        box.CellsU("Para.HorzAlign").ResultIU = 1
        box.CellsU("VerticalAlign").ResultIU = 1
        box.Text = edge.label
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"Не удалось оформить подпись {edge.label!r}: {exc}")


def _draw_shape_programmatically(page, kind: str, x: float, y: float, w: float, h: float,
                                  text: str, font_size_pt: int, warnings: List[str],
                                  font_name: Optional[str] = None):
    """Рисует фигуру ГОСТ программно, без использования встроенного мастера."""
    shape = None

    if kind == "terminator":
        shape = page.DrawRectangle(x, y, x + w, y + h)
        try:
            # ГОСТ-терминатор — «стадион»: полукруглые торцы.
            shape.CellsU("Rounding").FormulaU = f"{h / 2.0} in"
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"Не удалось задать скругление для терминатора: {exc}")

    elif kind == "preparation":
        # Шестиугольник (подготовка): боковые срезы 0.25*w.
        pts = [
            (x, y + 0.5 * h),
            (x + 0.25 * w, y + h),
            (x + 0.75 * w, y + h),
            (x + w, y + 0.5 * h),
            (x + 0.75 * w, y),
            (x + 0.25 * w, y),
            (x, y + 0.5 * h),
        ]
        return _draw_polyline_or_fallback(page, pts, text, font_size_pt, warnings,
                                          "Ошибка отрисовки шестиугольника (preparation)", font_name)

    elif kind == "manual_input":
        # Трапеция, верхняя сторона уже (0.5*w).
        pts = [
            (x, y),
            (x + 0.25 * w, y + h),
            (x + 0.75 * w, y + h),
            (x + w, y),
            (x, y),
        ]
        return _draw_polyline_or_fallback(page, pts, text, font_size_pt, warnings,
                                          "Ошибка отрисовки manual_input", font_name)

    elif kind == "manual_operation":
        # Трапеция наоборот: нижняя сторона уже.
        pts = [
            (x, y + h),
            (x + 0.25 * w, y),
            (x + 0.75 * w, y),
            (x + w, y + h),
            (x, y + h),
        ]
        return _draw_polyline_or_fallback(page, pts, text, font_size_pt, warnings,
                                          "Ошибка отрисовки manual_operation", font_name)

    elif kind == "display":
        # Прямоугольник с вогнутой левой стороной.
        inset = 0.15 * w
        pts = [
            (x + inset, y),
            (x + w, y),
            (x + w, y + h),
            (x + inset, y + h),
            (x, y + 0.5 * h),
            (x + inset, y),
        ]
        return _draw_polyline_or_fallback(page, pts, text, font_size_pt, warnings,
                                          "Ошибка отрисовки display", font_name)

    elif kind == "comment":
        shape = page.DrawRectangle(x, y, x + w, y + h)
        try:
            shape.CellsU("LinePattern").ResultIU = 2
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"Не удалось задать пунктир для комментария: {exc}")

    elif kind == "onpage_connector":
        # ГОСТ 19.701-90 «Соединитель» — окружность (d = 0.6a).
        shape = page.DrawOval(x, y, x + w, y + h)

    else:
        # process, decision, data, predefined_process, document
        # и любой неизвестный kind — базовый прямоугольник.
        shape = page.DrawRectangle(x, y, x + w, y + h)

    if shape is not None:
        _set_text_and_font(shape, text, font_size_pt, font_name)
    return shape


def _export_pdf_cascade(app, doc, page, pdf_path: Path, warnings: List[str]) -> None:
    """
    Каскадный экспорт PDF: ExportAsFixedFormat (вариант A, VIS_PRINT_ALL=0),
    затем page.Export, с проверками os.path.exists.
    """
    pdf_ok = False

    # Этап 1: родной PDF-экспорт Visio.
    try:
        doc.ExportAsFixedFormat(
            VIS_FIXED_FORMAT_PDF,
            str(pdf_path),
            VIS_DOC_EX_INTENT_PRINT,
            VIS_PRINT_ALL,
            0,
            0,
            False,
            True,
            False,
            False,
            False,
        )
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"ExportAsFixedFormat не сработал: {exc}; пробуем page.Export.")
    else:
        if os.path.exists(pdf_path) and os.path.getsize(pdf_path) > 0:
            pdf_ok = True
        else:
            warnings.append("ExportAsFixedFormat завершился, но PDF не создан или пуст; пробуем page.Export.")

    # Этап 2: резервный page.Export.
    if not pdf_ok:
        try:
            page.Export(str(pdf_path))
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"page.Export не сработал: {exc}.")
        else:
            if os.path.exists(pdf_path) and os.path.getsize(pdf_path) > 0:
                pdf_ok = True
            else:
                warnings.append("page.Export завершился, но PDF не создан или пуст.")

    if not pdf_ok:
        raise _BuildError("Не удалось экспортировать PDF ни одним из способов.", warnings)


def _build_visio(spec: SpecIn, vsdx_path: Path, pdf_path: Path) -> List[str]:
    """Основная функция построения схемы в Visio и экспорта PDF."""
    warnings: List[str] = []

    with _visio_lock:
        if pythoncom is not None:
            pythoncom.CoInitialize()

        app = None
        doc = None
        page = None
        stencil = None

        try:
            app = _create_visio_app()
            doc = app.Documents.Add("")
            page = app.ActivePage

            # Размер страницы.
            page.PageSheet.CellsU("PageWidth").ResultIU = float(spec.page.width_in)
            page.PageSheet.CellsU("PageHeight").ResultIU = float(spec.page.height_in)

            # Стенсил блок-схем.
            stencil, stencil_path, stencil_warnings = _open_basic_flowchart_stencil(app)
            warnings.extend(stencil_warnings)

            # Рисуем узлы.
            node_shapes = {}
            for node in spec.nodes:
                if node.kind not in _KINDS:
                    warnings.append(f"Неизвестный kind '{node.kind}' у узла {node.id}; использован прямоугольник.")

                x, y, w, h = float(node.x_in), float(node.y_in), float(node.w_in), float(node.h_in)
                shape = None

                master = _find_builtin_master(stencil, node.kind)
                if node.kind in _BUILTIN_MASTER_NAMES and master is None:
                    warnings.append(
                        f"Мастер для '{node.kind}' не найден в стенсиле; узел {node.id} отрисован программно."
                    )

                if master is not None:
                    try:
                        shape = page.Drop(master, x + w / 2.0, y + h / 2.0)
                        shape.CellsU("Width").ResultIU = w
                        shape.CellsU("Height").ResultIU = h
                        _set_text_and_font(shape, node.text, spec.font_size_pt, spec.font_name)
                    except Exception as exc:  # noqa: BLE001
                        warnings.append(
                            f"Не удалось разместить мастер для {node.id} ({node.kind}): {exc}; используем программную отрисовку."
                        )
                        shape = None

                if shape is None:
                    shape = _draw_shape_programmatically(
                        page, node.kind, x, y, w, h, node.text, spec.font_size_pt, warnings,
                        spec.font_name,
                    )

                if shape is None:
                    warnings.append(f"Не удалось создать фигуру для узла {node.id}.")
                    continue

                node_shapes[node.id] = shape

            # Рисуем рёбра.
            pending_labels: List[EdgeSpec] = []
            for edge in spec.edges:
                src_shape = node_shapes.get(edge.source)
                tgt_shape = node_shapes.get(edge.target)
                if src_shape is None or tgt_shape is None:
                    warnings.append(
                        f"Пропущено ребро {edge.source} -> {edge.target}: один из узлов не найден."
                    )
                    continue

                # Явный маршрут: рисуем отрезки по точкам, подписи — позже,
                # поверх всех линий.
                if edge.path:
                    _draw_path(
                        page,
                        [(p.x_in, p.y_in) for p in edge.path],
                        edge,
                        warnings,
                    )
                    if edge.label:
                        pending_labels.append(edge)
                    continue

                try:
                    connector = page.Drop(app.ConnectorToolDataObject, 0.0, 0.0)
                except Exception as exc:  # noqa: BLE001
                    warnings.append(f"Не удалось создать соединитель для {edge.source}->{edge.target}: {exc}")
                    continue

                try:
                    connector.CellsU("BeginX").GlueTo(src_shape.CellsU("PinX"))
                    connector.CellsU("EndX").GlueTo(tgt_shape.CellsU("PinX"))
                except Exception as exc:  # noqa: BLE001
                    warnings.append(f"Не удалось приклеить соединитель {edge.source}->{edge.target}: {exc}")

                # Стрелки.
                try:
                    connector.CellsU("EndArrow").ResultIU = 4
                    if edge.two_way:
                        connector.CellsU("BeginArrow").ResultIU = 4
                except Exception as exc:  # noqa: BLE001
                    warnings.append(f"Не удалось задать стрелки соединителя: {exc}")

                # Тип линии.
                if edge.style == "dashed":
                    try:
                        connector.CellsU("LinePattern").ResultIU = 2
                    except Exception as exc:  # noqa: BLE001
                        warnings.append(f"Не удалось задать пунктир для соединителя: {exc}")

                # Вес линии.
                try:
                    connector.CellsU("LineWeight").FormulaU = "1 pt"
                except Exception as exc:  # noqa: BLE001
                    warnings.append(f"Не удалось задать вес линии: {exc}")

                # Маршрутизация: предпочитаем прямую линию (1), если не сработает — прямоугольная (16).
                for route_val, route_name in ((1, "straight"), (16, "right-angle")):
                    try:
                        connector.CellsU("ShapeRouteStyle").ResultIU = route_val
                        break
                    except Exception as exc:  # noqa: BLE001
                        warnings.append(f"Не удалось задать ShapeRouteStyle={route_name} ({route_val}): {exc}")

                # Подпись ребра.
                if edge.label:
                    try:
                        connector.Text = edge.label
                        label_size = max(8, spec.font_size_pt - 2)
                        connector.CellsU("Char.Size").FormulaU = f"{label_size} pt"
                        # Белая подложка: иначе линия перечёркивает буквы.
                        connector.CellsU("TextBkgnd").ResultIU = 1
                        connector.CellsU("TextBkgndTrans").ResultIU = 0
                    except Exception as exc:  # noqa: BLE001
                        warnings.append(f"Не удалось добавить подпись к ребру {edge.source}->{edge.target}: {exc}")

            # Подписи с явной позицией — последними, чтобы лежали поверх линий.
            for edge in pending_labels:
                _draw_edge_label(page, edge, spec.font_size_pt, warnings, spec.font_name)

            # Закрываем стенсил, если он был открыт (фигуры уже независимы).
            if stencil is not None:
                try:
                    stencil.Close()
                except Exception as exc:  # noqa: BLE001
                    warnings.append(f"Не удалось закрыть стенсил: {exc}")
                stencil = None

            # Сохраняем .vsdx.
            doc.SaveAs(str(vsdx_path))
            if not os.path.exists(vsdx_path):
                raise _BuildError(f"Не удалось сохранить .vsdx: {vsdx_path}", warnings)

            # Экспортируем PDF каскадом.
            _export_pdf_cascade(app, doc, page, pdf_path, warnings)
            if not os.path.exists(pdf_path):
                raise _BuildError(f"Не удалось экспортировать PDF: {pdf_path}", warnings)

            return warnings

        finally:
            if stencil is not None:
                try:
                    stencil.Close()
                except Exception:
                    pass
            if doc is not None:
                try:
                    doc.Saved = True
                    doc.Close()
                except Exception:
                    pass
            if app is not None:
                try:
                    app.Quit()
                except Exception:
                    pass
            if pythoncom is not None:
                pythoncom.CoUninitialize()


@app.get("/health")
def health():
    """Проверяет доступность pywin32 и возможность активировать Visio."""
    pywin32_ok = win32 is not None and pythoncom is not None
    visio_ok = False

    if pywin32_ok:
        with _visio_lock:
            pythoncom.CoInitialize()
            app = None
            try:
                app = win32.DispatchEx("Visio.Application")
                _ = app.Version
                visio_ok = True
            except Exception:  # noqa: BLE001
                visio_ok = False
            finally:
                if app is not None:
                    try:
                        app.Quit()
                    except Exception:
                        pass
                pythoncom.CoUninitialize()

    return {
        "status": "ok",
        "pywin32_available": pywin32_ok,
        "visio_available": visio_ok,
    }


@app.get("/list_masters")
def list_masters():
    """Возвращает список мастеров из встроенного стенсила блок-схем."""
    _check_pywin32()
    warnings: List[str] = []

    with _visio_lock:
        pythoncom.CoInitialize()
        app = None
        stencil = None
        try:
            app = _create_visio_app()
            stencil, used_path, warnings = _open_basic_flowchart_stencil(app)

            if stencil is None:
                raise HTTPException(
                    status_code=500,
                    detail={
                        "error": "Не удалось открыть стенсил Basic Flowchart Shapes.",
                        "warnings": warnings,
                    },
                )

            masters = []
            try:
                for master in stencil.Masters:
                    try:
                        masters.append({"name": master.Name, "id": master.ID})
                    except Exception as exc:  # noqa: BLE001
                        warnings.append(f"Не удалось прочитать мастер: {exc}")
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"Ошибка перебора мастеров: {exc}")

            return {
                "status": "ok",
                "stencil_path": used_path,
                "masters": masters,
                "warnings": warnings,
            }

        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(
                status_code=500,
                detail={"error": str(exc), "warnings": warnings},
            ) from exc
        finally:
            if stencil is not None:
                try:
                    stencil.Close()
                except Exception:
                    pass
            if app is not None:
                try:
                    app.Quit()
                except Exception:
                    pass
            pythoncom.CoUninitialize()


@app.post("/build_and_export")
def build_and_export(job: SpecIn):
    """Автономный режим: JSON -> .vsdx + .pdf, оба файла возвращаются в base64."""
    _check_pywin32()
    try:
        with tempfile.TemporaryDirectory(prefix="visio_mcp_") as tmp_dir:
            tmp_root = Path(tmp_dir)
            vsdx_path = tmp_root / "in.vsdx"
            pdf_path = tmp_root / "out.pdf"

            warnings = _build_visio(job, vsdx_path, pdf_path)

            if not os.path.exists(vsdx_path):
                raise _BuildError(f"Файл .vsdx не найден после сборки: {vsdx_path}", warnings)
            if not os.path.exists(pdf_path):
                raise _BuildError(f"Файл .pdf не найден после сборки: {pdf_path}", warnings)

            return {
                "status": "ok",
                "vsdx_b64": base64.b64encode(vsdx_path.read_bytes()).decode("ascii"),
                "pdf_b64": base64.b64encode(pdf_path.read_bytes()).decode("ascii"),
                "warnings": warnings,
            }
    except _BuildError as exc:
        raise HTTPException(
            status_code=500,
            detail={"error": exc.message, "warnings": exc.warnings},
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail={"error": str(exc), "warnings": []},
        ) from exc


@app.post("/build_and_export_path")
def build_and_export_path(job: SpecInPath):
    """Режим общей папки: строит .vsdx и .pdf по Windows-путям (например, \\\\tsclient\\home\\...)."""
    _check_pywin32()
    try:
        vsdx_path = Path(job.vsdx_win_path)
        pdf_path = Path(job.pdf_win_path)
        warnings = _build_visio(job.spec, vsdx_path, pdf_path)

        if not os.path.exists(vsdx_path):
            raise _BuildError(f"Файл .vsdx не найден после сборки: {vsdx_path}", warnings)
        if not os.path.exists(pdf_path):
            raise _BuildError(f"Файл .pdf не найден после сборки: {pdf_path}", warnings)

        return {"status": "ok", "warnings": warnings}
    except _BuildError as exc:
        raise HTTPException(
            status_code=500,
            detail={"error": exc.message, "warnings": exc.warnings},
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail={"error": str(exc), "warnings": []},
        ) from exc


@app.post("/export_probe")
def export_probe(job: ExportProbeJob):
    """Проверяет, что экспортированный PDF действительно существует внутри VM."""
    try:
        exists = os.path.exists(job.pdf_win_path)
        size = os.path.getsize(job.pdf_win_path) if exists else 0
        return {
            "status": "ok",
            "exists": exists,
            "size": size,
            "pdf_win_path": job.pdf_win_path,
        }
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail={"error": str(exc), "warnings": []},
        ) from exc
