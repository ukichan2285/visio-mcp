"""
Центральная таблица символов блок-схем алгоритмов по ГОСТ 19.701-90 (ИСО 5807-85).

Геометрия задаётся через модуль ``a`` (мм) и соотношения ``b = 1.5 a``.
В Visio размеры указываются в дюймах; конвертация выполняется функцией ``node_size``.

Источники:
- ГОСТ 19.701-90 «ЕСПД. Схемы алгоритмов, программ, данных и систем. Условные обозначения и правила выполнения»
  (полный текст: https://files.stroyinf.ru/Data1/7/7707/)
- Эталон имён и геометрии: https://github.com/alvesev/gost-19-701-90-dia-shapes
"""

from __future__ import annotations

MM_PER_INCH = 25.4

#: Стандартный модуль символа по ГОСТ (размер по вертикали процесса) в миллиметрах.
DEFAULT_MODULE_MM = 15.0

#: Соотношение сторон бокса по умолчанию: ширина = 1.5 высоты.
DEFAULT_WIDTH_FACTOR = 1.5


GOST_SYMBOLS: dict[str, dict[str, object]] = {
    "terminator": {
        "name_ru": "Терминатор (начало/конец)",
        "w_mm": 1.5 * DEFAULT_MODULE_MM,
        "h_mm": 0.6 * DEFAULT_MODULE_MM,
        "rounding_mm": 0.2 * DEFAULT_MODULE_MM,
        "builtin_master": "Start/End",
        "draw_recipe": None,
        "note": "Скруглённый прямоугольник",
    },
    "process": {
        "name_ru": "Процесс",
        "w_mm": 1.5 * DEFAULT_MODULE_MM,
        "h_mm": 1.0 * DEFAULT_MODULE_MM,
        "builtin_master": "Process",
        "draw_recipe": None,
        "note": "Прямоугольник",
    },
    "decision": {
        "name_ru": "Решение",
        "w_mm": 2.0 * DEFAULT_MODULE_MM,
        "h_mm": 1.0 * DEFAULT_MODULE_MM,
        "builtin_master": "Decision",
        "draw_recipe": None,
        "note": "Ромб",
    },
    "data": {
        "name_ru": "Данные (ввод/вывод)",
        "w_mm": 1.5 * DEFAULT_MODULE_MM,
        "h_mm": 1.0 * DEFAULT_MODULE_MM,
        "shift_mm": 0.4 * DEFAULT_MODULE_MM,
        "builtin_master": "Data",
        "draw_recipe": None,
        "note": "Параллелограмм со сдвигом 0.4 a",
    },
    "predefined_process": {
        "name_ru": "Предопределённый процесс",
        "w_mm": 1.5 * DEFAULT_MODULE_MM,
        "h_mm": 1.0 * DEFAULT_MODULE_MM,
        "builtin_master": "Subprocess",
        "draw_recipe": None,
        "note": "Прямоугольник с двойными боковыми гранями",
    },
    "document": {
        "name_ru": "Документ",
        "w_mm": 1.5 * DEFAULT_MODULE_MM,
        "h_mm": 1.0 * DEFAULT_MODULE_MM,
        "builtin_master": "Document",
        "draw_recipe": None,
        "note": "Прямоугольник с волнистым нижним краем",
    },
    "preparation": {
        "name_ru": "Подготовка (цикл for/do-while)",
        "w_mm": 2.0 * DEFAULT_MODULE_MM,
        "h_mm": 1.0 * DEFAULT_MODULE_MM,
        "builtin_master": None,
        "draw_recipe": "hexagon_60deg",
        "note": "Шестиугольник с боковыми гранями 60°; b = 2a, чтобы выражение цикла помещалось в одну строку (ГОСТ допускает b = 1.5a…2a)",
    },
    "manual_input": {
        "name_ru": "Ручной ввод",
        "w_mm": 1.5 * DEFAULT_MODULE_MM,
        "h_mm": 1.0 * DEFAULT_MODULE_MM,
        "builtin_master": None,
        "draw_recipe": "trapezoid_top_narrow",
        "note": "Трапеция, верхнее основание уже нижнего",
    },
    "manual_operation": {
        "name_ru": "Ручная операция",
        "w_mm": 1.5 * DEFAULT_MODULE_MM,
        "h_mm": 1.0 * DEFAULT_MODULE_MM,
        "builtin_master": None,
        "draw_recipe": "trapezoid_bottom_narrow",
        "note": "Перевёрнутая трапеция",
    },
    "display": {
        "name_ru": "Дисплей",
        "w_mm": 1.5 * DEFAULT_MODULE_MM,
        "h_mm": 1.0 * DEFAULT_MODULE_MM,
        "builtin_master": None,
        "draw_recipe": "rectangle_concave_left",
        "note": "Прямоугольник с вогнутой левой стороной",
    },
    "onpage_connector": {
        "name_ru": "Соединитель на странице",
        "d_mm": 0.6 * DEFAULT_MODULE_MM,
        "builtin_master": "On-page reference",
        "draw_recipe": None,
        "note": "Круг диаметром 0.6 a с текстом-идентификатором",
    },
    "comment": {
        "name_ru": "Комментарий",
        "w_mm": 1.5 * DEFAULT_MODULE_MM,
        "h_mm": 1.0 * DEFAULT_MODULE_MM,
        "builtin_master": None,
        "draw_recipe": "dashed_rectangle",
        "note": "Прямоугольник с пунктирной границей",
    },
}


def supported_kinds() -> list[str]:
    """Возвращает список поддерживаемых видов узлов."""
    return list(GOST_SYMBOLS.keys())


def symbol_info(kind: str) -> dict[str, object]:
    """Возвращает описание символа по его kind."""
    if kind not in GOST_SYMBOLS:
        raise ValueError(
            f"Неизвестный вид узла '{kind}'. Допустимо: {', '.join(supported_kinds())}."
        )
    return dict(GOST_SYMBOLS[kind])


def node_size(kind: str, module_mm: float = DEFAULT_MODULE_MM) -> tuple[float, float]:
    """
    Возвращает размер узла (width_inch, height_inch) для заданного вида и модуля.

    Для круглого соединителя ``onpage_connector`` возвращается квадратная
    описанная область ``(d_inch, d_inch)``.

    Параметры
    ----------
    kind: str
        Вид узла из таблицы ``GOST_SYMBOLS``.
    module_mm: float
        Размер модуля ``a`` в миллиметрах (по умолчанию 15 мм).

    Возвращает
    ----------
    tuple[float, float]
        Ширина и высота узла в дюймах.
    """
    info = symbol_info(kind)
    scale = module_mm / DEFAULT_MODULE_MM

    if kind == "onpage_connector":
        d_mm = float(info["d_mm"]) * scale  # type: ignore[index]
        d_inch = d_mm / MM_PER_INCH
        return round(d_inch, 6), round(d_inch, 6)

    w_mm = float(info["w_mm"]) * scale  # type: ignore[index]
    h_mm = float(info["h_mm"]) * scale  # type: ignore[index]
    return round(w_mm / MM_PER_INCH, 6), round(h_mm / MM_PER_INCH, 6)


def geometry_table(module_mm: float = DEFAULT_MODULE_MM) -> dict[str, dict[str, object]]:
    """
    Возвращает полную таблицу символов с реальными размерами для заданного модуля.

    Удобно для справочных инструментов MCP-сервера.
    """
    table: dict[str, dict[str, object]] = {}
    for kind in supported_kinds():
        info = symbol_info(kind)
        if kind == "onpage_connector":
            d_mm = float(info["d_mm"]) * (module_mm / DEFAULT_MODULE_MM)
            table[kind] = {
                **info,
                "d_mm": round(d_mm, 2),
                "d_inch": round(d_mm / MM_PER_INCH, 4),
            }
        else:
            w_inch, h_inch = node_size(kind, module_mm)
            table[kind] = {
                **info,
                "w_mm": round(float(info["w_mm"]) * (module_mm / DEFAULT_MODULE_MM), 2),
                "h_mm": round(float(info["h_mm"]) * (module_mm / DEFAULT_MODULE_MM), 2),
                "w_inch": w_inch,
                "h_inch": h_inch,
            }
    return table
