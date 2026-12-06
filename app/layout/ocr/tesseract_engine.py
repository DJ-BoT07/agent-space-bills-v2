"""Tesseract behind the OcrEngine adapter: words, boxes and per-word confidence."""

from __future__ import annotations

from typing import Protocol

import numpy as np
import pytesseract

from app.layout.types import Word


class OcrEngine(Protocol):
    name: str

    def read(self, image: np.ndarray, page: int, langs: str) -> list[Word]: ...


class TesseractEngine:
    name = "tesseract"

    def __init__(self, psm: int = 4):
        self.psm = psm  # 4 = a single column of variable-size text; 6 = one uniform block

    def read(self, image: np.ndarray, page: int, langs: str) -> list[Word]:
        h, w = image.shape[:2]
        data = pytesseract.image_to_data(
            image, lang=langs, config=f"--psm {self.psm} --oem 1 -c preserve_interword_spaces=1",
            output_type=pytesseract.Output.DICT,
        )
        words: list[Word] = []
        for i, text in enumerate(data["text"]):
            text = (text or "").strip()
            conf = float(data["conf"][i])
            if not text or conf < 0:
                continue
            x, y, bw, bh = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
            words.append(Word(
                id=f"p{page}w{len(words)}", page=page, text=text,
                x0=float(x), top=float(y), x1=float(x + bw), bottom=float(y + bh),
                page_width=float(w), page_height=float(h), conf=round(conf / 100, 3), source="ocr",
                size=float(bh),
            ))
        return words


def get_engine(name: str) -> OcrEngine:
    if name == "tesseract":
        return TesseractEngine()
    raise ValueError(f"unknown OCR engine {name!r}")
