"""Identify a file by content (sha256 + magic bytes) and refuse what we cannot handle."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

MAX_BYTES = 25 * 1024 * 1024
MAX_PAGES = 20


class UnsupportedFile(ValueError):
    pass


@dataclass
class IngestedFile:
    path: Path
    sha256: str
    kind: str  # "pdf" | "image"
    size: int


def sniff(head: bytes) -> str | None:
    if head.startswith(b"%PDF"):
        return "pdf"
    if head.startswith(b"\x89PNG") or head.startswith(b"\xff\xd8\xff"):
        return "image"
    if head.startswith(b"II*\x00") or head.startswith(b"MM\x00*"):
        return "image"
    return None


def ingest(path: Path) -> IngestedFile:
    size = path.stat().st_size
    if size > MAX_BYTES:
        raise UnsupportedFile(f"file too large: {size} bytes (max {MAX_BYTES})")
    data = path.read_bytes()
    kind = sniff(data[:8])
    if kind is None:
        raise UnsupportedFile("not a PDF, PNG, JPEG or TIFF")
    if kind == "pdf":
        from app.layout.pdf_text import pdf_page_count

        if pdf_page_count(path) > MAX_PAGES:
            raise UnsupportedFile(f"more than {MAX_PAGES} pages")
    return IngestedFile(path=path, sha256=hashlib.sha256(data).hexdigest(), kind=kind, size=size)
