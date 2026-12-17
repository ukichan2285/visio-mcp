"""
Контрактные тесты интеграции с Windows VM Visio Bridge.

Проверяет, что payload, отправляемый в мост, удовлетворяет
pydantic-модели SpecIn из windows_vm_bridge/vis_win_bridge.py.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

from visio_gost_mcp.flowchart_model import Edge, FlowchartSpec, Node
from visio_gost_mcp.layout import layout_json, to_bridge_payload

# Добавляем каталог windows_vm_bridge в sys.path для импорта SpecIn.
_BRIDGE_DIR = Path(__file__).resolve().parent.parent / "windows_vm_bridge"
if str(_BRIDGE_DIR) not in sys.path:
    sys.path.insert(0, str(_BRIDGE_DIR))

from vis_win_bridge import SpecIn  # type: ignore  # noqa: E402


def _sample_spec() -> FlowchartSpec:
    """Типовая блок-схема: терминатор → процесс → решение → два процесса."""
    return FlowchartSpec(
        nodes=[
            Node(id="start", kind="terminator", text="Начало"),
            Node(id="read", kind="data", text="Ввод x"),
            Node(id="check", kind="decision", text="x > 0?"),
            Node(id="pos", kind="process", text="Положительная ветка"),
            Node(id="neg", kind="process", text="Отрицательная ветка"),
            Node(id="merge", kind="process", text="Объединение"),
            Node(id="end", kind="terminator", text="Конец"),
        ],
        edges=[
            Edge(source="start", target="read"),
            Edge(source="read", target="check"),
            Edge(source="check", target="pos", label="да"),
            Edge(source="check", target="neg", label="нет"),
            Edge(source="pos", target="merge"),
            Edge(source="neg", target="merge"),
            Edge(source="merge", target="end"),
        ],
    )


def _mock_client_class(handler):
    class _MockClient(httpx.Client):
        def __init__(self, *args, **kwargs):
            kwargs.pop("timeout", None)
            super().__init__(transport=httpx.MockTransport(handler), *args, **kwargs)

    return _MockClient


def test_payload_validates_against_spec_in():
    spec = _sample_spec()
    layout = layout_json(spec)
    payload = to_bridge_payload(spec, layout)

    # Главная проверка: pydantic-модель моста принимает payload без ошибок.
    validated = SpecIn(**payload)
    assert len(validated.nodes) == len(spec.nodes)
    assert len(validated.edges) == len(spec.edges)
    assert validated.page.format == "a4"
    assert validated.page.orientation == "portrait"
    assert validated.font_size_pt == int(spec.font_size_pt)


def test_y_axis_is_flipped():
    spec = _sample_spec()
    layout = layout_json(spec)
    payload = to_bridge_payload(spec, layout)

    # Найдём узлы первого и последнего слоя по исходной mm-раскладке.
    first_id = min(layout, key=lambda nid: layout[nid]["y_mm"])
    last_id = max(layout, key=lambda nid: layout[nid]["y_mm"])

    first_in = next(n for n in payload["nodes"] if n["id"] == first_id)
    last_in = next(n for n in payload["nodes"] if n["id"] == last_id)

    # После переворота Y первый слой (верх страницы) имеет БОЛЬШИЙ y_in.
    assert first_in["y_in"] > last_in["y_in"]


def test_nodes_fit_inside_page():
    spec = _sample_spec()
    layout = layout_json(spec)
    payload = to_bridge_payload(spec, layout)

    page_w = payload["page"]["width_in"]
    page_h = payload["page"]["height_in"]

    for node in payload["nodes"]:
        assert node["x_in"] >= 0, node
        assert node["y_in"] >= 0, node
        assert node["x_in"] + node["w_in"] <= page_w + 1e-6, node
        assert node["y_in"] + node["h_in"] <= page_h + 1e-6, node


def test_upload_payload_is_flat_spec_in():
    """В upload-режиме тело POST — сам SpecIn, без обёртки {"spec": ...}."""
    spec = _sample_spec()
    layout = layout_json(spec)
    payload = to_bridge_payload(spec, layout)

    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/build_and_export"
        body = json.loads(request.content)
        captured["body"] = body
        # Отвечаем минимальным корректным ответом.
        return httpx.Response(
            200,
            json={
                "status": "ok",
                "vsdx_b64": "dmVyeSBmYWtlIHZzZHg=",
                "pdf_b64": "dmVyeSBmYWtlIHBkZg==",
                "warnings": [],
            },
        )

    from visio_gost_mcp import bridge_client

    with patch(
        "visio_gost_mcp.bridge_client.httpx.Client", _mock_client_class(handler)
    ):
        bridge_client.build_and_export(
            spec_dict=payload,
            vsdx_path="/tmp/out.vsdx",
            pdf_path="/tmp/out.pdf",
        )

    body = captured["body"]
    assert "spec" not in body
    assert "layout" not in body
    assert "page" in body
    assert "nodes" in body
    assert "edges" in body
    assert "width_in" in body["page"]
    assert "x_in" in body["nodes"][0]
    assert "y_in" in body["nodes"][0]


def test_landscape_orientation_swaps_dimensions():
    spec = FlowchartSpec(
        nodes=[Node(id="a", kind="process")],
        page_format="a4",
        orientation="landscape",
    )
    payload = to_bridge_payload(spec, layout_json(spec))
    page = payload["page"]
    assert page["width_in"] > page["height_in"]


def test_explicit_path_and_label_are_converted_to_visio_inches():
    """Явный маршрут: мм от левого верхнего угла -> дюймы от левого нижнего."""
    spec = FlowchartSpec(
        nodes=[
            Node(id="a", kind="terminator", text="Начало", x_mm=10, y_mm=10),
            Node(id="b", kind="process", text="x", x_mm=10, y_mm=60),
        ],
        edges=[
            Edge(
                source="a",
                target="b",
                label="да",
                path=[[32.5, 25.0], [32.5, 60.0]],
                label_at=[40.0, 42.0],
                arrow=False,
            )
        ],
    )
    payload = to_bridge_payload(spec, layout_json(spec))
    edge = payload["edges"][0]

    page_h_mm = 297.0
    assert edge["path"][0]["x_in"] == pytest.approx(32.5 / 25.4)
    assert edge["path"][0]["y_in"] == pytest.approx((page_h_mm - 25.0) / 25.4)
    assert edge["path"][1]["y_in"] == pytest.approx((page_h_mm - 60.0) / 25.4)
    assert edge["label_x_in"] == pytest.approx(40.0 / 25.4)
    assert edge["label_y_in"] == pytest.approx((page_h_mm - 42.0) / 25.4)
    assert edge["arrow"] is False
    assert "label_at" not in edge

    # Мост принимает такой payload.
    SpecIn(**payload)


def test_edge_without_path_falls_back_to_connector():
    """Без path ребро идёт обычным коннектором, лишних ключей нет."""
    spec = _sample_spec()
    payload = to_bridge_payload(spec, layout_json(spec))
    edge = payload["edges"][0]
    assert "path" not in edge
    assert "label_x_in" not in edge
    assert edge["arrow"] is True
