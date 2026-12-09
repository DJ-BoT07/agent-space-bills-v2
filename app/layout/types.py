"""Layout primitives shared by the text-layer and OCR paths.

Geometry is kept in page units (PDF points or image pixels, top-left origin) for the
heuristics, and exposed normalised to 0-1 (`bbox`) for provenance and the UI.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

Source = Literal["text_layer", "ocr"]


@dataclass
class Word:
    id: str  # "p{page}w{n}"
    page: int  # 1-based
    text: str
    x0: float
    top: float
    x1: float
    bottom: float
    page_width: float
    page_height: float
    conf: float = 1.0  # 0-1; 1.0 for the text layer
    source: Source = "text_layer"
    size: float | None = None  # font size when known
    alts: list[tuple[str, float]] = field(default_factory=list)  # other OCR readings of this box
    ocr_check: str | None = None  # "agree" | "disagree" with the second OCR engine; None = unchecked
    ocr_check_by: str | None = None  # which reader settled the check: "rapidocr" or "vision:<model>"
    ocr_other: list[str] = field(default_factory=list)  # the second engine's text around this word
    tesseract: list[tuple[str, float]] = field(default_factory=list)  # Tesseract's readings as read, before any check
    ocr_vision: str | None = None  # the image model's reading when it was asked ("" = it could not read it)

    @property
    def bbox(self) -> tuple[float, float, float, float]:
        return (
            round(self.x0 / self.page_width, 4),
            round(self.top / self.page_height, 4),
            round(self.x1 / self.page_width, 4),
            round(self.bottom / self.page_height, 4),
        )

    @property
    def xc(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def yc(self) -> float:
        return (self.top + self.bottom) / 2

    @property
    def height(self) -> float:
        return self.bottom - self.top


@dataclass
class Line:
    id: str  # "p{page}l{n}"
    page: int
    words: list[Word]

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)

    @property
    def x0(self) -> float:
        return min(w.x0 for w in self.words)

    @property
    def x1(self) -> float:
        return max(w.x1 for w in self.words)

    @property
    def top(self) -> float:
        return min(w.top for w in self.words)

    @property
    def bottom(self) -> float:
        return max(w.bottom for w in self.words)


@dataclass
class PageLayout:
    page: int
    width: float
    height: float
    words: list[Word]
    lines: list[Line] = field(default_factory=list)
    source: Source = "text_layer"
    image_path: Path | None = None
    quality_flags: list[str] = field(default_factory=list)


@dataclass
class DocLayout:
    source_file: str
    sha256: str
    pages: list[PageLayout]

    def word(self, word_id: str) -> Word:
        return self._index()[word_id]

    def words(self, word_ids: list[str]) -> list[Word]:
        idx = self._index()
        return [idx[i] for i in word_ids if i in idx]

    def all_words(self) -> list[Word]:
        return [w for p in self.pages for w in p.words]

    def all_lines(self) -> list[Line]:
        return [ln for p in self.pages for ln in p.lines]

    def _index(self) -> dict[str, Word]:
        cache = getattr(self, "_word_index", None)
        if cache is None:
            cache = {w.id: w for w in self.all_words()}
            object.__setattr__(self, "_word_index", cache)
        return cache


def union_bbox(words: list[Word]) -> tuple[float, float, float, float] | None:
    if not words:
        return None
    boxes = [w.bbox for w in words]
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )
