"""Тесты валидации pydantic-моделей."""

from __future__ import annotations

import pytest

from visio_gost_mcp.flowchart_model import Edge, FlowchartSpec, Node


def test_duplicate_node_ids():
    with pytest.raises(ValueError) as exc_info:
        FlowchartSpec(
            nodes=[
                Node(id="a", kind="process"),
                Node(id="a", kind="process"),
            ]
        )
    assert "дублируются" in str(exc_info.value)


def test_unknown_kind():
    with pytest.raises(ValueError) as exc_info:
        Node(id="a", kind="foobar")
    assert "Неизвестный вид узла" in str(exc_info.value)


def test_invalid_module():
    with pytest.raises(ValueError):
        FlowchartSpec(nodes=[Node(id="a", kind="process")], module_mm=2.0)
    with pytest.raises(ValueError):
        FlowchartSpec(nodes=[Node(id="a", kind="process")], module_mm=50.0)


def test_invalid_font():
    with pytest.raises(ValueError):
        FlowchartSpec(nodes=[Node(id="a", kind="process")], font_size_pt=5.0)
    with pytest.raises(ValueError):
        FlowchartSpec(nodes=[Node(id="a", kind="process")], font_size_pt=20.0)


def test_broken_edge_source():
    with pytest.raises(ValueError) as exc_info:
        FlowchartSpec(
            nodes=[Node(id="a", kind="process")],
            edges=[Edge(source="missing", target="a")],
        )
    assert "несуществующий узел" in str(exc_info.value)


def test_broken_edge_target():
    with pytest.raises(ValueError) as exc_info:
        FlowchartSpec(
            nodes=[Node(id="a", kind="process")],
            edges=[Edge(source="a", target="missing")],
        )
    assert "несуществующий узел" in str(exc_info.value)


def test_invalid_edge_style():
    with pytest.raises(ValueError):
        Edge(source="a", target="b", style="dotted")


def test_negative_size_override():
    with pytest.raises(ValueError):
        Node(id="a", kind="process", width_mm=-10)
