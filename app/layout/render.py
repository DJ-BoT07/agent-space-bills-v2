"""Render pages to PNG (pypdfium2) for the review UI and, later, for OCR."""

from __future__ import annotations

from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image

Image.MAX_IMAGE_PIXELS = 50_000_000  # refuse decompression bombs


def render_pdf_pages(path: Path, out_dir: Path, dpi: int = 150) -> list[tuple[Path, int, int]]:
    """Write page-<n>.png for every page; return (path, width_px, height_px) per page."""
    out_dir.mkdir(parents=True, exist_ok=True)
    results: list[tuple[Path, int, int]] = []
    pdf = pdfium.PdfDocument(str(path))
    try:
        for i in range(len(pdf)):
            page = pdf[i]
            img = page.render(scale=dpi / 72).to_pil()
            target = out_dir / f"page-{i + 1}.png"
            img.save(target)
            results.append((target, img.width, img.height))
            page.close()
    finally:
        pdf.close()
    return results


def copy_image_page(path: Path, out_dir: Path) -> tuple[Path, int, int]:
    out_dir.mkdir(parents=True, exist_ok=True)
    with Image.open(path) as img:
        img = img.convert("RGB")
        target = out_dir / "page-1.png"
        img.save(target)
        return target, img.width, img.height
