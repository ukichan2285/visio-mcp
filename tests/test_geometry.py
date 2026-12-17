"""Тесты таблицы символов ГОСТ 19.701-90."""

from __future__ import annotations

import math

import pytest

from visio_gost_mcp.gost_geometry import (
    DEFAULT_MODULE_MM,
    MM_PER_INCH,
    geometry_table,
    node_size,
    supported_kinds,
)


def test_supported_kinds_contains_core_symbols():
    kinds = supported_kinds()
    for kind in (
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
    ):
        assert kind in kinds


def test_process_proportions():
    w, h = node_size("process", DEFAULT_MODULE_MM)
    assert math.isclose(h, DEFAULT_MODULE_MM / MM_PER_INCH, rel_tol=1e-6)
    assert math.isclose(w, 1.5 * DEFAULT_MODULE_MM / MM_PER_INCH, rel_tol=1e-6)


def test_decision_wider_than_process():
    w_proc, _ = node_size("process", DEFAULT_MODULE_MM)
    w_dec, _ = node_size("decision", DEFAULT_MODULE_MM)
    assert math.isclose(w_dec / w_proc, 2.0 / 1.5, rel_tol=1e-6)


def test_module_scaling():
    w15, h15 = node_size("process", 15.0)
    w30, h30 = node_size("process", 30.0)
    assert math.isclose(w30 / w15, 2.0, rel_tol=1e-6)
    assert math.isclose(h30 / h15, 2.0, rel_tol=1e-6)


def test_onpage_connector_is_square():
    w, h = node_size("onpage_connector", DEFAULT_MODULE_MM)
    assert math.isclose(w, h, rel_tol=1e-6)
    assert math.isclose(w, 0.6 * DEFAULT_MODULE_MM / MM_PER_INCH, rel_tol=1e-6)


def test_geometry_table_contains_dimensions():
    table = geometry_table(DEFAULT_MODULE_MM)
    for kind in supported_kinds():
        assert kind in table
        assert "w_inch" in table[kind] or "d_inch" in table[kind]
        assert "name_ru" in table[kind]


def test_unknown_kind_raises():
    from visio_gost_mcp.gost_geometry import symbol_info

    with pytest.raises(ValueError):
        symbol_info("unknown")
