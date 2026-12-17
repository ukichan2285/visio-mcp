"""
Рендеринг страниц PDF в PNG для визуальной самопроверки ИИ-агентом.

Логика полностью повторяет ``render_pdf_to_pngs`` из docx-gost-mcp:
аналог pdf2image через встроенный PyMuPDF без системного poppler-utils.
"""

from __future__ import annotations

from pathlib import Path

import pymupdf


def render_pdf_to_pngs(
    pdf_path: str | Path,
    output_dir: str | Path | None = None,
    dpi: int = 140,
    pages: list[int] | None = None,
) -> list[dict]:
    """
    Конвертирует страницы PDF в PNG-изображения.

    Возвращает список словарей с путями и PNG-байтами для отдачи агенту как ImageContent.
    """
    src = Path(pdf_path).expanduser().resolve()
    if not src.exists():
        raise FileNotFoundError(f"PDF не найден: {src}")

    out_dir = (
        Path(output_dir).expanduser().resolve()
        if output_dir
        else src.parent / f"{src.stem}_pages"
    )
    out_dir.mkdir(parents=True, exist_ok=True)

    doc = pymupdf.open(src)
    total = len(doc)
    selected_indices = (
        [p - 1 for p in pages if 1 <= p <= total]
        if pages
        else list(range(total))
    )

    zoom = dpi / 72.0
    matrix = pymupdf.Matrix(zoom, zoom)
    rendered: list[dict] = []

    for idx in selected_indices:
        page = doc[idx]
        pix = page.get_pixmap(matrix=matrix, alpha=False)
        png_bytes = pix.tobytes("png")
        img_path = out_dir / f"page_{idx + 1:02d}.png"
        img_path.write_bytes(png_bytes)
        rendered.append(
            {
                "page_number": idx + 1,
                "image_path": str(img_path),
                "width_px": pix.width,
                "height_px": pix.height,
                "png_bytes": png_bytes,
            }
        )

    doc.close()
    return rendered
