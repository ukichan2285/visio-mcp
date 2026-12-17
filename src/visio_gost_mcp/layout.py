"""
Детерминированная раскладка блок-схемы по ГОСТ 19.701-90.

Алгоритм:
1. Ранжирование топологическим путём наибольшей длины (longest path) по DAG.
   Циклы обрабатываются DFS с временными/постоянными метками без падения.
2. Ручной ``rank`` доминирует над вычисленным.
3. Внутри слоя — сортировка по barycenter (2 прохода) для уменьшения пересечений.
4. Назначение координат: tb — строки сверху вниз, lr — столбцы слева направо.

Функция ``layout`` чистая: одинаковый ``FlowchartSpec`` всегда даёт
одинаковые координаты.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Iterable

from .flowchart_model import Edge, FlowchartSpec, Node
from .gost_geometry import node_size

#: Отступ от края страницы, мм.
PAGE_MARGIN_MM = 15.0

#: Расстояние между узлами по основной оси раскладки, мм.
MAIN_GAP_MM = 20.0

#: Расстояние между узлами внутри слоя, мм.
CROSS_GAP_MM = 15.0


def _adjacency(nodes: list[Node], edges: list[Edge]) -> dict[str, list[str]]:
    """Исходящие рёбра для каждого узла."""
    adj: dict[str, list[str]] = {n.id: [] for n in nodes}
    for e in edges:
        adj[e.source].append(e.target)
    return adj


def _in_degrees(nodes: list[Node], edges: list[Edge]) -> dict[str, int]:
    indeg: dict[str, int] = {n.id: 0 for n in nodes}
    for e in edges:
        indeg[e.target] += 1
    return indeg


def _dfs_back_edges(succs: dict[str, list[str]]) -> set[tuple[str, str]]:
    """
    Определяет обратные рёбра циклов детерминированным DFS-обходом.

    Ребро u -> v считается обратным, только если v — «серый» узел
    (т.е. предок u в текущем стеке обхода). Это стандартная техника
    удаления циклов в layered-раскладках (Sugiyama/Graphviz).

    Важно: критерий «источник достижим из цели» здесь НЕ подходит —
    достижимость считается через все рёбра, включая сами обратные,
    из-за чего исключалась бы вся петля цикла целиком.
    """
    color: dict[str, int] = {nid: 0 for nid in succs}  # 0 white, 1 gray, 2 black
    back: set[tuple[str, str]] = set()

    for root in sorted(succs):
        if color[root] != 0:
            continue
        color[root] = 1
        stack: list[tuple[str, object]] = [(root, iter(sorted(succs[root])))]
        while stack:
            node, it = stack[-1]
            advanced = False
            for nxt in it:  # type: ignore[union-attr]
                if color[nxt] == 1:
                    # v — предок u в стеке обхода: обратное ребро цикла.
                    back.add((node, nxt))
                elif color[nxt] == 0:
                    color[nxt] = 1
                    stack.append((nxt, iter(sorted(succs[nxt]))))
                    advanced = True
                    break
            if not advanced:
                color[node] = 2
                stack.pop()

    return back


def _longest_path_rank(nodes: list[Node], edges: list[Edge]) -> dict[str, int]:
    """
    Присваивает ранги узлам как длину наибольшего пути ОТ истока ДО узла.

    Истоки получают ранг 0 и располагаются в начале (сверху при tb).

    Обратные рёбра циклов определяются DFS-обходом (см. ``_dfs_back_edges``)
    и исключаются из ранжирования. Иначе алгоритм Кана буксует: входящая
    степень цели петли никогда не достигает нуля, и все узлы ниже по
    потоку остаются необработанными с рангом 0 (наблюдавшийся дефект:
    узлы после петли «сваливались» в слой истока).
    """
    node_ids = {n.id for n in nodes}
    succs: dict[str, list[str]] = {n.id: [] for n in nodes}
    for e in edges:
        if e.source in node_ids and e.target in node_ids:
            succs[e.source].append(e.target)

    back_edges = _dfs_back_edges(succs)

    # Входящие степени и предки считаются без обратных рёбер.
    preds: dict[str, list[str]] = {n.id: [] for n in nodes}
    for e in edges:
        if (
            e.source in node_ids
            and e.target in node_ids
            and (e.source, e.target) not in back_edges
        ):
            preds[e.target].append(e.source)

    indeg: dict[str, int] = {n.id: len(preds[n.id]) for n in nodes}
    ranks: dict[str, int] = {n.id: 0 for n in nodes}

    # Топологическая сортировка Кана с вычислением longest path.
    queue = sorted(n.id for n in nodes if indeg[n.id] == 0)
    idx = 0
    while idx < len(queue):
        cur = queue[idx]
        idx += 1
        for nxt in sorted(succs[cur]):
            if (cur, nxt) in back_edges:
                continue
            ranks[nxt] = max(ranks[nxt], ranks[cur] + 1)
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                queue.append(nxt)

    # Узлы, оставшиеся в неразорванном цикле, получают ранг 0 по умолчанию.
    return ranks


def _assign_ranks(spec: FlowchartSpec) -> dict[str, int]:
    """Объединяет вычисленные ранги с ручными rank узлов."""
    computed = _longest_path_rank(spec.nodes, spec.edges)
    result: dict[str, int] = {}
    for node in spec.nodes:
        if node.rank is not None:
            result[node.id] = node.rank
        else:
            result[node.id] = computed[node.id]
    return result


def _barycenter_order(
    layer: list[str],
    prev_layer: list[str],
    node_index_in_layer: dict[str, int],
) -> list[str]:
    """
    Сортирует слой по средней позиции соседей из предыдущего слоя.
    Изолированные узлы остаются на своих местах (barycenter = ∞).
    """
    prev_pos = {nid: idx for idx, nid in enumerate(prev_layer)}
    pairs: list[tuple[float, str]] = []
    for nid in layer:
        idx = node_index_in_layer.get(nid)
        if idx is None or idx not in prev_pos:
            pairs.append((float("inf"), nid))
        else:
            pairs.append((float(prev_pos[nid]), nid))
    return [nid for _, nid in sorted(pairs, key=lambda x: (x[0], x[1]))]


def _sort_layers(
    layers: dict[int, list[str]],
    edges: list[Edge],
    node_rank: dict[str, int],
) -> dict[int, list[str]]:
    """Упорядочивает узлы внутри слоёв для уменьшения пересечений."""
    # Построим позиции узлов в исходном списке (для barycenter-инициализации).
    order_index: dict[str, int] = {}
    for rank, layer in sorted(layers.items()):
        for idx, nid in enumerate(layer):
            order_index[nid] = idx

    # Внутренний индекс: порядковый номер в предыдущем слое (для barycenter).
    def index_for(node_id: str, layer: list[str]) -> int | None:
        try:
            return layer.index(node_id)
        except ValueError:
            return None

    incoming: dict[str, list[str]] = {nid: [] for nid in node_rank}
    for e in edges:
        incoming[e.target].append(e.source)

    sorted_layers: dict[int, list[str]] = {}
    sorted_ranks = sorted(layers.keys())
    for rank in sorted_ranks:
        layer = layers[rank]
        if rank == sorted_ranks[0]:
            # Первый слой сортируем по исходному порядку id для детерминизма.
            sorted_layers[rank] = sorted(layer)
            continue

        prev = sorted_layers[sorted_ranks[sorted_ranks.index(rank) - 1]]
        # Barycenter: средний индекс предков в предыдущем слое.
        def avg_pred(nid: str) -> float:
            preds = [p for p in incoming[nid] if p in prev]
            if not preds:
                return float("inf")
            return sum(index_for(p, prev) or 0 for p in preds) / len(preds)

        sorted_layers[rank] = sorted(layer, key=lambda nid: (avg_pred(nid), nid))

    # Второй проход: refine соседями.
    for _ in range(1):
        for rank in sorted_ranks[1:]:
            prev = sorted_layers[sorted_ranks[sorted_ranks.index(rank) - 1]]
            node_index_in_layer = {nid: idx for idx, nid in enumerate(prev)}
            sorted_layers[rank] = _barycenter_order(
                sorted_layers[rank], prev, node_index_in_layer
            )

    return sorted_layers


def _place_coordinates(
    spec: FlowchartSpec,
    ranks: dict[str, int],
) -> dict[str, tuple[float, float, float, float]]:
    """
    Назначает координаты узлам.

    Возвращает dict[node_id] = (x_mm, y_mm, w_mm, h_mm).
    Узлы с ручным x_mm/y_mm исключаются из авто-раскладки.
    """
    layers: dict[int, list[str]] = {}
    for nid, rank in ranks.items():
        layers.setdefault(rank, []).append(nid)

    sorted_layers = _sort_layers(layers, spec.edges, ranks)

    node_map = spec.node_dict()
    placement: dict[str, tuple[float, float, float, float]] = {}

    # Сначала фиксируем размеры всех узлов.
    for node in spec.nodes:
        w_inch, h_inch = node_size(node.kind, spec.module_mm)
        w_mm = node.width_mm if node.width_mm is not None else w_inch * 25.4
        h_mm = node.height_mm if node.height_mm is not None else h_inch * 25.4
        placement[node.id] = (0.0, 0.0, w_mm, h_mm)

    # Координаты по основной оси.
    main_cursor = PAGE_MARGIN_MM
    main_positions: dict[str, float] = {}

    direction = spec.direction
    for rank in sorted(sorted_layers.keys()):
        layer = sorted_layers[rank]
        # Максимальный размер слоя по основной оси.
        main_size = max(placement[nid][3 if direction == "tb" else 2] for nid in layer)

        cross_positions: list[tuple[float, float]] = []
        cross_cursor = PAGE_MARGIN_MM
        for nid in layer:
            w_mm, h_mm = placement[nid][2], placement[nid][3]
            cross_size = h_mm if direction == "tb" else w_mm
            cross_positions.append((cross_cursor, cross_size))
            cross_cursor += cross_size + CROSS_GAP_MM

        for nid, (cross_start, _) in zip(layer, cross_positions):
            w_mm, h_mm = placement[nid][2], placement[nid][3]
            if direction == "tb":
                x_mm = cross_start
                y_mm = main_cursor
            else:
                x_mm = main_cursor
                y_mm = cross_start
            main_positions[nid] = (x_mm, y_mm)

        main_cursor += main_size + MAIN_GAP_MM

    # Центрирование: каждый слой центрируется по поперечной оси страницы,
    # весь блок содержимого — по главной оси (симметричные поля ГОСТ-листа).
    page_w_mm, page_h_mm = _page_size_mm(spec)

    if main_positions:
        # 1) Поперечная ось: центрирование каждого слоя относительно страницы.
        for rank in sorted_layers:
            layer = sorted_layers[rank]
            if not layer:
                continue
            cross_total = sum(
                (placement[nid][2] if direction == "tb" else placement[nid][3])
                for nid in layer
            ) + CROSS_GAP_MM * (len(layer) - 1)
            page_cross = page_w_mm if direction == "tb" else page_h_mm
            offset = max(PAGE_MARGIN_MM, (page_cross - cross_total) / 2.0)
            cross_idx = 0 if direction == "tb" else 1
            current_min = min(main_positions[nid][cross_idx] for nid in layer)
            delta = offset - current_min
            for nid in layer:
                x, y = main_positions[nid]
                main_positions[nid] = (
                    (x + delta, y) if direction == "tb" else (x, y + delta)
                )

        # 2) Главная ось: центрирование всего блока (симметричные поля).
        axis_idx = 1 if direction == "tb" else 0
        size_idx = 3 if direction == "tb" else 2
        lo = min(main_positions[nid][axis_idx] for nid in main_positions)
        hi = max(
            main_positions[nid][axis_idx] + placement[nid][size_idx]
            for nid in main_positions
        )
        page_main = page_h_mm if direction == "tb" else page_w_mm
        delta_main = (page_main - hi - lo) / 2.0
        if delta_main > 0:
            for nid in main_positions:
                x, y = main_positions[nid]
                main_positions[nid] = (
                    (x, y + delta_main) if direction == "tb" else (x + delta_main, y)
                )

    # Применяем вычисленные координаты и ручные override.
    final: dict[str, tuple[float, float, float, float]] = {}
    for node in spec.nodes:
        x_mm, y_mm = main_positions[node.id]
        w_mm, h_mm = placement[node.id][2], placement[node.id][3]
        if node.x_mm is not None:
            x_mm = node.x_mm
        if node.y_mm is not None:
            y_mm = node.y_mm
        final[node.id] = (x_mm, y_mm, w_mm, h_mm)

    return final


def layout(spec: FlowchartSpec) -> dict[str, tuple[float, float, float, float]]:
    """
    Выполняет детерминированную раскладку блок-схемы.

    Возвращает словарь ``{node_id: (x_mm, y_mm, w_mm, h_mm)}``.
    Узлы с заданными ``x_mm``/``y_mm`` не участвуют в автоматическом
    позиционировании, но сохраняют свои размеры.
    """
    ranks = _assign_ranks(spec)
    return _place_coordinates(spec, ranks)


def layout_json(spec: FlowchartSpec) -> dict[str, dict[str, float]]:
    """Возвращает раскладку в виде удобного JSON-словаря."""
    result = layout(spec)
    return {
        nid: {"x_mm": x, "y_mm": y, "w_mm": w, "h_mm": h}
        for nid, (x, y, w, h) in result.items()
    }


#: Размеры страницы в миллиметрах.
PAGE_SIZES_MM: dict[str, tuple[float, float]] = {
    "a4": (210.0, 297.0),
    "a3": (297.0, 420.0),
}


def _page_size_mm(spec: FlowchartSpec) -> tuple[float, float]:
    """Возвращает размеры страницы (width_mm, height_mm) с учётом ориентации."""
    fmt = spec.page_format.lower()
    if fmt not in PAGE_SIZES_MM:
        raise ValueError(f"Неизвестный формат страницы '{fmt}'. Допустимо: a4, a3.")
    w_mm, h_mm = PAGE_SIZES_MM[fmt]
    if spec.orientation == "landscape":
        w_mm, h_mm = h_mm, w_mm
    return w_mm, h_mm


def to_bridge_payload(
    spec: FlowchartSpec,
    layout: dict[str, dict[str, float]],
) -> dict:
    """
    Преобразует спецификацию и раскладку в контрактный payload для Visio Bridge.

    Контракт моста (SpecIn):
    - page: {width_in, height_in, format, orientation}
    - font_size_pt: int
    - nodes: [{id, kind, text, x_in, y_in, w_in, h_in}]
    - edges: [{source, target, label, style, two_way}]

    Важно: Visio использует левый-нижний угол origin, Y растёт ВВЕРХ,
    поэтому выполняется переворот оси Y относительно mm-раскладки
    (где Y растёт вниз от верхнего края).
    """
    page_w_mm, page_h_mm = _page_size_mm(spec)
    page_w_in = page_w_mm / 25.4
    page_h_in = page_h_mm / 25.4

    node_map = spec.node_dict()
    nodes_out: list[dict] = []
    for node in spec.nodes:
        pos = layout[node.id]
        x_mm = pos["x_mm"]
        y_mm = pos["y_mm"]
        w_mm = pos["w_mm"]
        h_mm = pos["h_mm"]
        # Переворот оси Y: левый-нижний угол в дюймах.
        x_in = x_mm / 25.4
        y_in = (page_h_mm - y_mm - h_mm) / 25.4
        nodes_out.append(
            {
                "id": node.id,
                "kind": node.kind,
                "text": node.text,
                "x_in": round(x_in, 6),
                "y_in": round(y_in, 6),
                "w_in": round(w_mm / 25.4, 6),
                "h_in": round(h_mm / 25.4, 6),
            }
        )

    edges_out = []
    for edge in spec.edges:
        item = edge.model_dump()
        # Маршрут и подпись заданы в мм от левого верхнего угла — переводим
        # в координаты Visio (дюймы, начало в левом нижнем углу).
        if edge.path:
            item["path"] = [
                {
                    "x_in": round(px / 25.4, 6),
                    "y_in": round((page_h_mm - py) / 25.4, 6),
                }
                for px, py in edge.path
            ]
        else:
            item.pop("path", None)

        if edge.label_at is not None:
            lx, ly = edge.label_at
            item["label_x_in"] = round(lx / 25.4, 6)
            item["label_y_in"] = round((page_h_mm - ly) / 25.4, 6)
            item["label_w_in"] = round(edge.label_w_mm / 25.4, 6)
            item["label_h_in"] = round(edge.label_h_mm / 25.4, 6)
        else:
            for key in ("label_x_in", "label_y_in", "label_w_in", "label_h_in"):
                item.pop(key, None)

        for key in ("label_at", "label_w_mm", "label_h_mm"):
            item.pop(key, None)
        edges_out.append(item)

    payload = {
        "page": {
            "width_in": round(page_w_in, 6),
            "height_in": round(page_h_in, 6),
            "format": spec.page_format,
            "orientation": spec.orientation,
        },
        "font_size_pt": int(spec.font_size_pt),
        "nodes": nodes_out,
        "edges": edges_out,
    }
    if spec.font_name:
        payload["font_name"] = spec.font_name
    return payload
