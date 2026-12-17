"""Тесты in-memory менеджера сессий."""

from __future__ import annotations

import pytest

from visio_gost_mcp.flowchart_model import FlowchartSpec
from visio_gost_mcp.session import SessionManager


def test_create_and_get_session():
    mgr = SessionManager()
    mgr.create("s1")
    session = mgr.get("s1")
    assert session.session_id == "s1"
    assert session.spec.nodes == []


def test_get_unknown_session():
    mgr = SessionManager()
    with pytest.raises(KeyError) as exc_info:
        mgr.get("missing")
    assert "Сессия" in str(exc_info.value)


def test_replace_spec():
    mgr = SessionManager()
    spec = FlowchartSpec(nodes=[{"id": "a", "kind": "process", "text": "A"}])
    mgr.replace_spec("s1", spec)
    session = mgr.get("s1")
    assert len(session.spec.nodes) == 1
    assert session.spec.nodes[0].id == "a"


def test_add_nodes_and_edges():
    mgr = SessionManager()
    mgr.create("s1")
    mgr.add_nodes("s1", [{"id": "a", "kind": "process"}, {"id": "b", "kind": "process"}])
    mgr.add_edges("s1", [{"source": "a", "target": "b"}])
    session = mgr.get("s1")
    assert len(session.spec.nodes) == 2
    assert len(session.spec.edges) == 1


def test_add_duplicate_node_raises():
    mgr = SessionManager()
    mgr.create("s1")
    mgr.add_nodes("s1", [{"id": "a", "kind": "process"}])
    with pytest.raises(ValueError):
        mgr.add_nodes("s1", [{"id": "a", "kind": "process"}])


def test_remove_node_cascades_edges():
    mgr = SessionManager()
    mgr.create("s1")
    mgr.add_nodes("s1", [{"id": "a", "kind": "process"}, {"id": "b", "kind": "process"}])
    mgr.add_edges("s1", [{"source": "a", "target": "b"}])
    mgr.remove_node("s1", "a")
    session = mgr.get("s1")
    assert len(session.spec.nodes) == 1
    assert len(session.spec.edges) == 0


def test_update_node():
    mgr = SessionManager()
    mgr.create("s1")
    mgr.add_nodes("s1", [{"id": "a", "kind": "process", "text": "old"}])
    mgr.update_node("s1", "a", text="new", kind="terminator")
    session = mgr.get("s1")
    assert session.spec.nodes[0].text == "new"
    assert session.spec.nodes[0].kind == "terminator"


def test_update_edge():
    mgr = SessionManager()
    mgr.create("s1")
    mgr.add_nodes("s1", [{"id": "a", "kind": "process"}, {"id": "b", "kind": "process"}])
    mgr.add_edges("s1", [{"source": "a", "target": "b", "label": ""}])
    mgr.update_edge("s1", "a", "b", label="да", style="dashed")
    session = mgr.get("s1")
    assert session.spec.edges[0].label == "да"
    assert session.spec.edges[0].style == "dashed"


def test_last_result_storage():
    mgr = SessionManager()
    mgr.create("s1")
    mgr.set_last_result("s1", {"vsdx_path": "/tmp/a.vsdx", "pdf_path": "/tmp/a.pdf"})
    session = mgr.get("s1")
    assert session.last_result["pdf_path"] == "/tmp/a.pdf"
