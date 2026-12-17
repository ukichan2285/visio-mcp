"""Тесты HTTP-клиента Visio Bridge без реального VM."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

from visio_gost_mcp import bridge_client


def _mock_client_class(handler):
    """Возвращает подменный класс httpx.Client с заданным MockTransport."""

    class _MockClient(httpx.Client):
        def __init__(self, *args, **kwargs):
            kwargs.pop("timeout", None)
            super().__init__(transport=httpx.MockTransport(handler), *args, **kwargs)

    return _MockClient


def test_upload_mode_success(tmp_path, monkeypatch):
    vsdx_b64 = "dmVyeSBmYWtlIHZzZHg="
    pdf_b64 = "dmVyeSBmYWtlIHBkZg=="

    spec_in = {
        "page": {
            "width_in": 8.2677,
            "height_in": 11.6929,
            "format": "a4",
            "orientation": "portrait",
        },
        "font_size_pt": 12,
        "nodes": [
            {"id": "a", "kind": "terminator", "text": "Начало", "x_in": 1, "y_in": 10, "w_in": 0.9, "h_in": 0.4}
        ],
        "edges": [],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/build_and_export"
        body = json.loads(request.content)
        # Теперь тело — сам SpecIn, без обёртки {"spec": ...}.
        assert "spec" not in body
        assert body["page"]["format"] == "a4"
        assert body["nodes"][0]["id"] == "a"
        return httpx.Response(
            200,
            json={
                "status": "ok",
                "vsdx_b64": vsdx_b64,
                "pdf_b64": pdf_b64,
                "warnings": [],
            },
        )

    monkeypatch.setenv("VISIO_BRIDGE_URL", "http://test-bridge")
    with patch("visio_gost_mcp.bridge_client.httpx.Client", _mock_client_class(handler)):
        vsdx_out = tmp_path / "out.vsdx"
        pdf_out = tmp_path / "out.pdf"
        result = bridge_client.build_and_export(
            spec_dict=spec_in,
            vsdx_path=vsdx_out,
            pdf_path=pdf_out,
        )

    assert result["status"] == "ok"
    assert result["vsdx_path"] == str(vsdx_out)
    assert result["pdf_path"] == str(pdf_out)
    assert vsdx_out.read_bytes() == b"very fake vsdx"
    assert pdf_out.read_bytes() == b"very fake pdf"


def test_500_raises_runtime_error(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="Internal Server Error")

    monkeypatch.setenv("VISIO_BRIDGE_URL", "http://test-bridge")
    with patch("visio_gost_mcp.bridge_client.httpx.Client", _mock_client_class(handler)):
        with pytest.raises(RuntimeError) as exc_info:
            bridge_client.check_health()

    text = str(exc_info.value)
    assert "Microsoft Visio" in text
    assert "README_VM_INSTALL.md" in text


def test_linux_path_to_winapps_unc():
    result = bridge_client.linux_path_to_winapps_unc(
        Path("/home/ivan/docs/out.vsdx"),
        linux_root="/home/ivan",
        win_root=r"\\tsclient\home",
    )
    assert result == r"\\tsclient\home\docs\out.vsdx"
