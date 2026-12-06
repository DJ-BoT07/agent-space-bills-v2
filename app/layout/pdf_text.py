"""Read words and their boxes from a PDF's text layer (pdfplumber, MIT licence)."""

from __future__ import annotations

from pathlib import Path

import pdfplumber

from app.layout.types import Word


def read_pdf_words(path: Path) -> list[tuple[float, float, list[Word]]]:
    """Return (width, height, words) per page. Coordinates are relative to the CropBox."""
    pages: list[tuple[float, float, list[Word]]] = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            n = page.page_number
            x_off, y_off = page.bbox[0], page.bbox[1]
            raw = page.extract_words(extra_attrs=["size"], keep_blank_chars=False)
            words = [
                Word(
                    id=f"p{n}w{i}",
                    page=n,
                    text=w["text"],
                    x0=float(w["x0"]) - x_off,
                    top=float(w["top"]) - y_off,
                    x1=float(w["x1"]) - x_off,
                    bottom=float(w["bottom"]) - y_off,
                    page_width=float(page.width),
                    page_height=float(page.height),
                    conf=1.0,
                    source="text_layer",
                    size=float(w.get("size") or 0) or None,
                )
                for i, w in enumerate(raw)
            ]
            pages.append((float(page.width), float(page.height), words))
    return pages


def pdf_page_count(path: Path) -> int:
    with pdfplumber.open(path) as pdf:
        return len(pdf.pages)
