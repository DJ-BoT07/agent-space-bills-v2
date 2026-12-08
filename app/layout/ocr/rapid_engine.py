"""Second OCR reader (RapidOCR: PaddleOCR models on ONNX) used to *check* Tesseract's words.

RapidOCR reads text lines and often glues words together ('2Tip187.5000'), and it gives one
score per line, so it is not used as the primary reader (per-word boxes and confidences are
needed for provenance). Instead, for every Tesseract word, the RapidOCR line covering it is
searched for the same token:

  agree     one of Tesseract's readings of the word (from either pass) appears in the
            RapidOCR line: that reading is kept and its confidence is the higher of the two
  disagree  RapidOCR read that spot, but none of Tesseract's readings appear in it
  (none)    RapidOCR found no text there: no evidence either way

Two engines with different models agreeing on the same characters is independent evidence;
the assembler trusts agreed numbers and refuses disagreed ones.
"""

from __future__ import annotations

import re
from functools import lru_cache

import numpy as np

from app.layout.types import Word
from app.normalise.text import fold


@lru_cache(maxsize=1)
def _engine():
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR()


def read_lines(image: np.ndarray) -> list[tuple[float, float, float, float, str, float]]:
    """(x0, y0, x1, y1, text, score) per detected text line, in the image's pixel coordinates."""
    rgb = np.stack([image] * 3, axis=-1) if image.ndim == 2 else image
    result, _ = _engine()(rgb)
    out = []
    for box, text, score in result or []:
        xs, ys = [p[0] for p in box], [p[1] for p in box]
        out.append((min(xs), min(ys), max(xs), max(ys), str(text), float(score)))
    return out


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", fold(text)).strip(".,;:")


def _contains(haystack: str, needle: str) -> bool:
    """`needle` occurs in `haystack` and is not part of a longer number: '403.19' is not
    found in '1,403.19' (a digit or separator before it), but '187.5000' is found in
    '2tip187.5000' (glued words)."""
    if not needle:
        return False
    numeric = any(c.isdigit() for c in needle)
    for m in re.finditer(re.escape(needle), haystack):
        before = haystack[m.start() - 1] if m.start() > 0 else ""
        after = haystack[m.end()] if m.end() < len(haystack) else ""
        # (note: '"" in ".,"' is True in Python, hence the explicit emptiness checks)
        joined_before = bool(before) and (before.isdigit() or before in ".,")
        joined_after = bool(after) and (after.isdigit() or after in ".,")
        if numeric and (joined_before or joined_after):
            continue  # part of a longer number
        return True
    return False


def cross_check(words: list[Word], lines: list[tuple[float, float, float, float, str, float]]) -> dict[str, int]:
    """Mark each word agree / disagree / unchecked against RapidOCR lines (in place)."""
    counts = {"agree": 0, "disagree": 0, "unchecked": 0}
    for w in words:
        if len(_norm(w.text)) < 2:
            counts["unchecked"] += 1
            continue
        pad = 0.3 * w.height
        covering = [ln for ln in lines
                    if ln[0] - pad <= w.xc <= ln[2] + pad and ln[1] - pad <= w.yc <= ln[3] + pad]
        if not covering:
            counts["unchecked"] += 1
            continue
        readings = [(w.text, w.conf)] + list(w.alts)
        match = None
        for text, conf in readings:
            for ln in covering:
                if _contains(_norm(ln[4]), _norm(text)):
                    match = (text, max(conf, ln[5]))
                    break
            if match:
                break
        if match:
            w.text, w.conf, w.ocr_check, w.ocr_check_by = match[0], round(match[1], 3), "agree", "rapidocr"
            counts["agree"] += 1
        else:
            w.ocr_check = "disagree"
            w.ocr_other = [ln[4] for ln in covering]  # kept so a third reader can side with one engine
            counts["disagree"] += 1
    return counts
