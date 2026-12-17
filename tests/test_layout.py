"""Тесты детерминированной раскладки блок-схем."""

from __future__ import annotations

import pytest

from visio_gost_mcp.flowchart_model import Edge, FlowchartSpec, Node
from visio_gost_mcp.layout import layout, layout_json


def _simple_spec() -> FlowchartSpec:
    return FlowchartSpec(
        nodes=[
            Node(id="start", kind="terminator", text="Начало"),
            Node(id="ask", kind="decision", text="Условие"),
            Node(id="proc1", kind="process", text="Действие 1"),
            Node(id="proc2", kind="process", text="Действие 2"),
            Node(id="end", kind="terminator", text="Конец"),
        ],
        edges=[
            Edge(source="start", target="ask"),
            Edge(source="ask", target="proc1", label="да"),
            Edge(source="ask", target="proc2", label="нет"),
            Edge(source="proc1", target="end"),
            Edge(source="proc2", target="end"),
        ],
    )


def test_layout_determinism():
    spec = _simple_spec()
    a = layout(spec)
    b = layout(spec)
    assert set(a.keys()) == set(b.keys())
    for nid in a:
        assert a[nid] == pytest.approx(b[nid], abs=1e-9)


def test_manual_rank_respected():
    spec = _simple_spec()
    spec.nodes[1].rank = 0  # ask на тот же слой, что и start
    result = layout(spec)
    assert result["start"][1] == pytest.approx(result["ask"][1], abs=1e-6)


def test_manual_position_respected():
    spec = _simple_spec()
    spec.nodes[0].x_mm = 123.45
    spec.nodes[0].y_mm = 67.89
    result = layout(spec)
    assert result["start"][0] == pytest.approx(123.45, abs=1e-6)
    assert result["start"][1] == pytest.approx(67.89, abs=1e-6)


def test_no_intersections_within_layer():
    spec = _simple_spec()
    result = layout(spec)
    layers: dict[float, list[tuple[float, float]]] = {}
    for nid, (x, y, w, h) in result.items():
        layers.setdefault(round(y, 6), []).append((x, x + w))
    for layer in layers.values():
        layer_sorted = sorted(layer)
        for i in range(len(layer_sorted) - 1):
            assert layer_sorted[i][1] < layer_sorted[i + 1][0]


def test_cycle_does_not_crash():
    spec = FlowchartSpec(
        nodes=[
            Node(id="a", kind="process"),
            Node(id="b", kind="process"),
            Node(id="c", kind="process"),
        ],
        edges=[
            Edge(source="a", target="b"),
            Edge(source="b", target="c"),
            Edge(source="c", target="a"),
        ],
    )
    result = layout(spec)
    assert set(result.keys()) == {"a", "b", "c"}


def test_back_edge_does_not_stall_ranking():
    """
    Регрессионный тест: обратное ребро цикла не должно блокировать
    топологическую сортировку Кана (ранее все узлы после цели петли
    получали ранг 0 и сваливались в слой истока).
    """
    spec = FlowchartSpec(
        nodes=[
            Node(id="n1", kind="terminator", text="Начало"),
            Node(id="n2", kind="process", text="Шаг 1"),
            Node(id="n3", kind="process", text="Тело цикла"),
            Node(id="n4", kind="process", text="Инкремент"),
            Node(id="n5", kind="decision", text="Условие?"),
            Node(id="n6", kind="terminator", text="Конец"),
        ],
        edges=[
            Edge(source="n1", target="n2"),
            Edge(source="n2", target="n3"),
            Edge(source="n3", target="n4"),
            Edge(source="n4", target="n5"),
            Edge(source="n5", target="n6", label="нет"),
            Edge(source="n5", target="n3", label="да"),  # обратное ребро
        ],
    )
    from visio_gost_mcp.layout import _longest_path_rank

    ranks = _longest_path_rank(spec.nodes, spec.edges)
    assert ranks == {
        "n1": 0,
        "n2": 1,
        "n3": 2,
        "n4": 3,
        "n5": 4,
        "n6": 5,
    }, f"Ранги сломаны: {ranks}"

    # И полная раскладка: узлы идут строго сверху вниз без обрушения в слой истока.
    result = layout(spec)
    ys = [result[f"n{i}"][1] for i in range(1, 7)]
    assert ys == sorted(ys), f"Основная ось не монотонна: {ys}"
    # «Начало» и «Конец» не в одном слое.
    assert ys[0] != ys[5]


def test_lr_direction_changes_axis():
    spec = _simple_spec()
    spec_tb = spec.model_copy()
    spec_lr = spec.model_copy()
    spec_lr.direction = "lr"
    tb = layout(spec_tb)
    lr = layout(spec_lr)
    # В tb y растёт вниз; в lr x растёт вправо.
    assert tb["start"][1] < tb["end"][1]
    assert lr["start"][0] < lr["end"][0]


def test_layout_json_shape():
    spec = _simple_spec()
    result = layout_json(spec)
    for nid, data in result.items():
        assert set(data.keys()) == {"x_mm", "y_mm", "w_mm", "h_mm"}
