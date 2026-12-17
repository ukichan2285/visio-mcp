"""
MCP-сервер visio-gost-mcp.

Построение блок-схем алгоритмов по ГОСТ 19.701-90 (ИСО 5807-85)
в Microsoft Visio внутри Windows VM через COM-мост.

Linux-сторона (этот сервер):
- хранит спецификацию блок-схемы в памяти;
- выполняет детерминированную раскладку;
- отправляет спецификацию в Windows VM Visio Bridge;
- получает .vsdx + .pdf и рендерит страницы в PNG.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
from pathlib import Path
from typing import Any

try:
    from mcp.server.mcpserver import Image, MCPServer
except ImportError:  # pragma: no cover - fallback для mcp 1.x
    from mcp.server.fastmcp import FastMCP as MCPServer, Image  # type: ignore

from mcp.types import ImageContent, TextContent

from . import bridge_client
from .flowchart_model import Edge, FlowchartSpec, Node
from .gost_geometry import geometry_table
from .layout import layout_json, to_bridge_payload
from .render import render_pdf_to_pngs
from .session import SessionManager

mcp = MCPServer(
    "visio-gost-mcp",
    instructions=(
        "Сервер для построения блок-схем алгоритмов по ГОСТ 19.701-90 в Microsoft Visio. "
        "Порядок работы: "
        "1) Ознакомьтесь с символами через list_gost_symbols. "
        "2) Проверьте связь с VM через health_check. "
        "3) Соберите диаграмму через build_flowchart (или add_nodes/add_edges пошагово). "
        "4) При необходимости измените узлы/рёбра и вызовите rebuild. "
        "5) Визуально проверьте результат через render_diagram_pages."
    ),
)

sessions = SessionManager()


def _json_str(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2)


def _output_paths(
    output_path: str | None, session_id: str
) -> tuple[Path, Path]:
    """Возвращает пути .vsdx и .pdf по умолчанию или из аргумента."""
    if output_path:
        vsdx = Path(output_path).expanduser().resolve()
    else:
        vsdx = Path.home() / "visio_output" / f"{session_id}.vsdx"
    pdf = vsdx.with_suffix(".pdf")
    vsdx.parent.mkdir(parents=True, exist_ok=True)
    return vsdx, pdf


@mcp.tool()
def list_gost_symbols(module_mm: float = 15.0) -> str:
    """
    Возвращает справочную таблицу символов ГОСТ 19.701-90:
    название, геометрические пропорции, доступный Visio-master и способ отрисовки.
    """
    return _json_str(geometry_table(module_mm))


@mcp.tool()
def health_check() -> str:
    """Проверяет доступность моста Microsoft Visio в Windows VM."""
    return _json_str(bridge_client.check_health())


@mcp.tool()
def inspect_stencil() -> str:
    """
    Возвращает список мастер-фигур, реально доступных в Visio VM.
    Полезно для отладки имён stencil при локализации.
    """
    return _json_str(bridge_client.list_masters())


@mcp.tool()
def build_flowchart(
    session_id: str = "default",
    output_path: str | None = None,
    nodes: list[dict[str, Any]] | None = None,
    edges: list[dict[str, Any]] | None = None,
    module_mm: float = 15.0,
    direction: str = "tb",
    page_format: str = "a4",
    orientation: str = "portrait",
    font_size_pt: float = 12.0,
) -> str:
    """
    Строит блок-схему по спецификации и экспортирует её из Visio VM.

    Возвращает пути к .vsdx и .pdf, предупреждения и статистику.
    """
    spec = FlowchartSpec(
        nodes=[Node(**n) for n in (nodes or [])],
        edges=[Edge(**e) for e in (edges or [])],
        module_mm=module_mm,
        direction=direction,
        page_format=page_format,
        orientation=orientation,
        font_size_pt=font_size_pt,
    )
    sessions.replace_spec(session_id, spec)

    layout = layout_json(spec)
    vsdx_file, pdf_file = _output_paths(output_path, session_id)

    bridge_payload = to_bridge_payload(spec, layout)

    result = bridge_client.build_and_export(
        spec_dict=bridge_payload,
        vsdx_path=vsdx_file,
        pdf_path=pdf_file,
    )
    sessions.set_last_result(session_id, result)

    summary = {
        "status": result.get("status", "ok"),
        "engine": result.get("engine"),
        "vsdx_path": result["vsdx_path"],
        "pdf_path": result["pdf_path"],
        "warnings": result.get("warnings", []),
        "nodes_count": len(spec.nodes),
        "edges_count": len(spec.edges),
    }
    return _json_str(summary)


@mcp.tool()
def add_nodes(session_id: str, nodes: list[dict[str, Any]]) -> str:
    """Добавляет узлы к текущей сессии."""
    session = sessions.add_nodes(session_id, nodes)
    return _json_str(
        {
            "status": "ok",
            "session_id": session_id,
            "nodes_count": len(session.spec.nodes),
            "edges_count": len(session.spec.edges),
        }
    )


@mcp.tool()
def add_edges(session_id: str, edges: list[dict[str, Any]]) -> str:
    """Добавляет рёбра к текущей сессии."""
    session = sessions.add_edges(session_id, edges)
    return _json_str(
        {
            "status": "ok",
            "session_id": session_id,
            "nodes_count": len(session.spec.nodes),
            "edges_count": len(session.spec.edges),
        }
    )


@mcp.tool()
def update_node(
    session_id: str,
    node_id: str,
    text: str | None = None,
    kind: str | None = None,
    rank: int | None = None,
    x_mm: float | None = None,
    y_mm: float | None = None,
    width_mm: float | None = None,
    height_mm: float | None = None,
) -> str:
    """Обновляет поля узла в текущей сессии."""
    session = sessions.update_node(
        session_id=session_id,
        node_id=node_id,
        text=text,
        kind=kind,
        rank=rank,
        x_mm=x_mm,
        y_mm=y_mm,
        width_mm=width_mm,
        height_mm=height_mm,
    )
    return _json_str(
        {
            "status": "ok",
            "session_id": session_id,
            "nodes_count": len(session.spec.nodes),
            "edges_count": len(session.spec.edges),
        }
    )


@mcp.tool()
def update_edge(
    session_id: str,
    source: str,
    target: str,
    label: str | None = None,
    style: str | None = None,
    two_way: bool | None = None,
) -> str:
    """Обновляет ребро source → target в текущей сессии."""
    session = sessions.update_edge(
        session_id=session_id,
        source=source,
        target=target,
        label=label,
        style=style,
        two_way=two_way,
    )
    return _json_str(
        {
            "status": "ok",
            "session_id": session_id,
            "nodes_count": len(session.spec.nodes),
            "edges_count": len(session.spec.edges),
        }
    )


@mcp.tool()
def remove_node(session_id: str, node_id: str) -> str:
    """Удаляет узел и все связанные с ним рёбра."""
    session = sessions.remove_node(session_id, node_id)
    return _json_str(
        {
            "status": "ok",
            "session_id": session_id,
            "removed_node": node_id,
            "nodes_count": len(session.spec.nodes),
            "edges_count": len(session.spec.edges),
        }
    )


@mcp.tool()
def get_flowchart(session_id: str = "default") -> str:
    """Возвращает текущую спецификацию, раскладку и пути экспортированных файлов."""
    session = sessions.get(session_id)
    return _json_str(
        {
            "session_id": session_id,
            "spec": session.spec.model_dump(),
            "layout": layout_json(session.spec),
            "last_result": session.last_result,
        }
    )


@mcp.tool()
def rebuild(session_id: str = "default", output_path: str | None = None) -> str:
    """Пересобирает диаграмму из текущей сессии с новой раскладкой и экспортом."""
    session = sessions.get(session_id)
    layout = layout_json(session.spec)
    vsdx_file, pdf_file = _output_paths(output_path, session_id)

    bridge_payload = to_bridge_payload(session.spec, layout)

    result = bridge_client.build_and_export(
        spec_dict=bridge_payload,
        vsdx_path=vsdx_file,
        pdf_path=pdf_file,
    )
    sessions.set_last_result(session_id, result)

    summary = {
        "status": result.get("status", "ok"),
        "engine": result.get("engine"),
        "vsdx_path": result["vsdx_path"],
        "pdf_path": result["pdf_path"],
        "warnings": result.get("warnings", []),
        "nodes_count": len(session.spec.nodes),
        "edges_count": len(session.spec.edges),
    }
    return _json_str(summary)


@mcp.tool()
def render_diagram_pages(
    session_id: str | None = None,
    pdf_path: str | None = None,
    dpi: int = 140,
    pages: list[int] | None = None,
) -> list[TextContent | ImageContent]:
    """
    Рендерит страницы PDF-диаграммы в PNG и отдаёт их агенту для визуальной проверки.

    Если ``pdf_path`` не указан, берётся путь из сессии.
    """
    target_pdf = pdf_path
    if target_pdf is None:
        session = sessions.get(session_id)
        target_pdf = session.last_result.get("pdf_path")
        if not target_pdf:
            raise FileNotFoundError(
                f"PDF для сессии '{session_id or 'default'}' ещё не создан. "
                "Сначала вызовите build_flowchart или rebuild."
            )

    rendered = render_pdf_to_pngs(pdf_path=target_pdf, dpi=dpi, pages=pages)
    meta = [
        {
            "page_number": r["page_number"],
            "image_path": r["image_path"],
            "resolution": f"{r['width_px']}x{r['height_px']}",
        }
        for r in rendered
    ]
    out: list[TextContent | ImageContent] = [
        TextContent(
            type="text",
            text=_json_str({"pdf_path": target_pdf, "pages": meta}),
        )
    ]
    for r in rendered:
        out.append(TextContent(type="text", text=f"Страница {r['page_number']}:"))
        out.append(Image(data=r["png_bytes"], format="png").to_image_content())
    return out


@mcp.tool()
def render_existing_pdf_pages(
    pdf_path: str,
    dpi: int = 140,
    pages: list[int] | None = None,
) -> list[TextContent | ImageContent]:
    """Рендерит страницы любого существующего PDF в PNG."""
    rendered = render_pdf_to_pngs(pdf_path=pdf_path, dpi=dpi, pages=pages)
    meta = [
        {
            "page_number": r["page_number"],
            "image_path": r["image_path"],
            "resolution": f"{r['width_px']}x{r['height_px']}",
        }
        for r in rendered
    ]
    out: list[TextContent | ImageContent] = [
        TextContent(
            type="text",
            text=_json_str({"pdf_path": pdf_path, "pages": meta}),
        )
    ]
    for r in rendered:
        out.append(TextContent(type="text", text=f"Страница {r['page_number']}:"))
        out.append(Image(data=r["png_bytes"], format="png").to_image_content())
    return out


def main() -> None:
    parser = argparse.ArgumentParser(
        description="MCP-сервер для построения блок-схем ГОСТ 19.701-90 в Microsoft Visio"
    )
    parser.add_argument(
        "--transport",
        choices=["stdio", "sse", "streamable-http"],
        default="stdio",
        help="Транспорт MCP (по умолчанию stdio для Claude Desktop / Cursor / Claude Code)",
    )
    args = parser.parse_args()
    mcp.run(transport=args.transport)


if __name__ == "__main__":
    main()
