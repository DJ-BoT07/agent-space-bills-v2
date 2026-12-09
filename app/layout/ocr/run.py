"""OCR one page image: clean up, read twice, keep the more confident reading per word.

Pass A reads the deskewed grayscale page; pass B a contrast-stretched copy (faint print
becomes darker). For every word box, the reading with the higher Tesseract confidence
wins; a word only one pass found is kept. The deskewed image is saved as the page image,
so word boxes line up with what the review UI shows.
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from app.config import get_settings
from app.layout.lines import group_lines
from app.layout.ocr.preprocess import prepare
from app.layout.ocr.tesseract_engine import TesseractEngine, get_engine
from app.layout.types import PageLayout, Word
from app.pipeline import progress


def _stretch(gray: np.ndarray, lo: float = 0.5, hi: float = 60) -> np.ndarray:
    p_lo, p_hi = np.percentile(gray, [lo, hi])
    out = np.clip((gray.astype(np.float32) - p_lo) / max(p_hi - p_lo, 1.0), 0, 1)
    return (out * 255).astype(np.uint8)


def _iou(a: Word, b: Word) -> float:
    ix = max(0.0, min(a.x1, b.x1) - max(a.x0, b.x0))
    iy = max(0.0, min(a.bottom, b.bottom) - max(a.top, b.top))
    inter = ix * iy
    union = (a.x1 - a.x0) * (a.bottom - a.top) + (b.x1 - b.x0) * (b.bottom - b.top) - inter
    return inter / union if union > 0 else 0.0


def merge_passes(primary: list[Word], secondary: list[Word]) -> list[Word]:
    out: list[Word] = []
    used: set[int] = set()
    for w in primary:
        touching = [(i, s) for i, s in enumerate(secondary) if _iou(w, s) > 0.0 and i not in used]
        same = [(i, s) for i, s in touching if _iou(w, s) > 0.4]
        if len(same) == 1 and same[0][1].conf > w.conf:
            s = same[0][1]
            s.alts.append((w.text, w.conf))  # keep the other pass's reading for the cross-check
            out.append(s)  # same box read better by the other pass
        elif len(touching) > 1 and all(s.conf > w.conf for _, s in touching):
            out.extend(s for _, s in touching)  # one weak merged word vs. several confident split ones
        else:
            # every other reading of (part of) this box is an alternative for the cross-check
            w.alts.extend((s.text, s.conf) for _, s in touching if s.text != w.text)
            out.append(w)
        used.update(i for i, _ in touching)
    out.extend(s for i, s in enumerate(secondary) if i not in used)
    for n, w in enumerate(sorted(out, key=lambda w: (w.top, w.x0))):
        w.id = f"p{w.page}w{n}"
    return sorted(out, key=lambda w: (w.top, w.x0))


def ocr_image(img: Image.Image, page: int, image_out: Path) -> PageLayout:
    settings = get_settings()
    # The watermark-suppressed image from prepare() is not used: on the sample scan the stamp is
    # the same grey as the text and adaptive thresholding erased the text too (measured, see
    # design doc §5.3). A contrast-stretched copy is read instead.
    progress.within_page(0.03, "OCR: cleaning up the image (grey, size, straightening)")
    level, _clean, angle = prepare(img)
    engine = get_engine(settings.ocr_engine)
    progress.within_page(0.1, "OCR: Tesseract, first pass")
    first = engine.read(_stretch(level), page, settings.ocr_langs)
    progress.within_page(0.42, "OCR: Tesseract, second pass")
    second = (TesseractEngine(psm=6) if isinstance(engine, TesseractEngine) else engine).read(level, page, settings.ocr_langs)
    words = merge_passes(first, second)
    for w in words:  # kept as read, for the comparison shown to a person (checks may change w.text)
        w.tesseract = [(w.text, w.conf)] + [a for a in w.alts if a[0] != w.text]
    flags: list[str] = []
    if settings.ocr_second_engine == "rapidocr":
        progress.within_page(0.72, "OCR: RapidOCR, checking every word")
        try:
            from app.layout.ocr.rapid_engine import cross_check, read_lines

            counts = cross_check(words, read_lines(level))
            flags.append(f"ocr_cross_check_agree{counts['agree']}_disagree{counts['disagree']}")
        except Exception as exc:  # noqa: BLE001 - the second engine is a check, not a dependency
            flags.append(f"second_ocr_unavailable:{type(exc).__name__}")
    cv2.imwrite(str(image_out), level)
    h, w = level.shape
    layout = PageLayout(page=page, width=float(w), height=float(h), words=words, source="ocr",
                        image_path=image_out)
    layout.quality_flags.extend(flags)
    layout.lines = group_lines(words, page)
    if abs(angle) >= 0.5:
        layout.quality_flags.append(f"deskewed_{angle:+.2f}deg")
    return layout
