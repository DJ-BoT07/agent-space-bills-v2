"""What each OCR reader read on a scanned bill, for a person to compare in the UI.

Tesseract reads every word (two passes), RapidOCR checks each word against its own reading
of the line, and on request an image-reading model is asked about the words the two engines
read differently. This file lists, per OCR'd page, how often they agreed, and per word the
readings side by side: every word the engines disputed, and every word a field was read from.

A PDF with a text layer is read from that layer, not by OCR. On request the engines are run
on its pages anyway (build_text_layer_check): each OCR word is then also compared with the PDF's
own text at that spot, which shows how the engines do on a clean page and catches a PDF whose
hidden text says something other than what is printed.

Written next to the page images (cache/<sha256>/ocr-comparison.json), not into results/:
the result file stays the brief's output, and the comparison is how it was read.
"""

from __future__ import annotations

import json
from pathlib import Path

from app.layout.ocr.rapid_engine import _norm
from app.layout.types import DocLayout, PageLayout, Word

FILE_NAME = "ocr-comparison.json"


def _word(w: Word) -> dict:
    return {
        "id": w.id,
        "page": w.page,
        "bbox": list(w.bbox),
        "text": w.text,  # the reading the service kept
        "conf": round(w.conf, 3),
        "tesseract": [{"text": t, "conf": round(c, 3)} for t, c in (w.tesseract or [(w.text, w.conf)])],
        "rapidocr": " | ".join(w.ocr_other) if w.ocr_other else None,  # its text around the word
        "model": w.ocr_vision,  # None: not asked; "": could not read it
        "check": w.ocr_check,  # agree | disagree | None (the second engine found no text there)
        "by": w.ocr_check_by,  # rapidocr | vision:<model>
    }


def build(doc: DocLayout, word_ids_by_field: dict[str, list[str]], image_model: str | None = None) -> dict | None:
    pages = [p for p in doc.pages if p.source == "ocr" and p.words]
    if not pages:
        return None  # a text-layer PDF: nothing was OCR'd
    summary, words, by_id = [], {}, {}
    for p in pages:
        settled = [w for w in p.words if (w.ocr_check_by or "").startswith("vision:")]
        summary.append({
            "page": p.page,
            "words": len(p.words),
            "agree": sum(w.ocr_check == "agree" and not (w.ocr_check_by or "").startswith("vision:") for w in p.words),
            "disagree": sum(w.ocr_check == "disagree" for w in p.words),
            "unchecked": sum(w.ocr_check is None for w in p.words),
            "settled_by_model": len(settled),
            "asked_model": sum(w.ocr_vision is not None for w in p.words),
        })
        for w in p.words:
            by_id[w.id] = w
            if w.ocr_check == "disagree" or w.ocr_vision is not None:
                words[w.id] = _word(w)
    fields = {}
    for key, ids in word_ids_by_field.items():
        ocr_ids = [i for i in ids if i in by_id]
        if ocr_ids:
            fields[key] = ocr_ids
            for i in ocr_ids:
                words.setdefault(i, _word(by_id[i]))
    engines = ["tesseract", "rapidocr"] + ([f"vision:{image_model}"] if image_model else [])
    return {"mode": "scan", "engines": engines, "image_model": image_model, "pages": summary,
            "words": sorted(words.values(), key=lambda w: (w["page"], w["bbox"][1], w["bbox"][0])),
            "fields": fields}


def _covered(ocr: Word, text_words: list[Word]) -> list[Word]:
    """The PDF's own words at an OCR word's spot (normalised page coordinates), left to right."""
    x0, y0, x1, y1 = ocr.bbox
    pad = 0.1 * (y1 - y0)
    hits = []
    for t in text_words:
        tx0, ty0, tx1, ty1 = t.bbox
        cx, cy = (tx0 + tx1) / 2, (ty0 + ty1) / 2
        ox, oy = (x0 + x1) / 2, (y0 + y1) / 2
        if (x0 - pad <= cx <= x1 + pad and y0 - pad <= cy <= y1 + pad) or (tx0 <= ox <= tx1 and ty0 <= oy <= ty1):
            hits.append(t)
    return sorted(hits, key=lambda t: t.x0)


def matches_text_layer(w: Word, text_layer: str | None, split: bool = False) -> bool | None:
    """An engine reading equals the PDF's text there. split: the OCR word covers only part of a
    longer PDF word (the two cut the text at different places); then being a part of it matches."""
    if text_layer is None:
        return None
    target = _norm(text_layer)
    if not any(c.isalnum() for c in target):
        return None  # a separator mark ('·', '|'): not text to compare
    readings = [_norm(t) for t, _ in [(w.text, w.conf)] + list(w.tesseract)]
    if "".join(dict.fromkeys(_norm(t) for t, _ in w.tesseract)) == target:
        return True  # one box over several PDF words, read in pieces by the two passes
    return any(r == target or (split and len(r) >= 2 and r in target) for r in readings)


def _noise(w: Word, median_h: float) -> bool:
    """A 'word' read from a table rule, a box or a picture: far taller than the page's text."""
    return median_h > 0 and (w.bottom - w.top) > 2.5 * median_h


def build_text_layer_check(text_pages: list[PageLayout], ocr_pages: list[PageLayout],
                           field_boxes: dict[str, tuple[int, list[float]]]) -> dict:
    """Compare the OCR engines with a PDF's text layer, page by page. field_boxes: field key ->
    (page, normalised bbox) as stored, to list each field's words."""
    text_by_page = {p.page: p.words for p in text_pages}
    summary, words, by_page = [], {}, {}
    for p in ocr_pages:
        same = differ = no_text = noise = 0
        heights = sorted(w.bottom - w.top for w in p.words)
        median_h = heights[len(heights) // 2] if heights else 0.0
        for w in p.words:
            if _noise(w, median_h):
                noise += 1
                continue
            hits = _covered(w, text_by_page.get(p.page, []))
            layer = " ".join(t.text for t in hits) if hits else None
            split = len(hits) == 1 and (w.bbox[2] - w.bbox[0]) < 0.8 * (hits[0].bbox[2] - hits[0].bbox[0])
            match = matches_text_layer(w, layer, split)
            same += match is True
            differ += match is False
            no_text += match is None
            entry = {**_word(w), "text_layer": layer, "matches_text_layer": match}
            by_page.setdefault(p.page, []).append(entry)
            if match is False or w.ocr_check == "disagree":
                words[w.id] = entry
        summary.append({
            "page": p.page, "words": len(p.words) - noise,
            "agree": sum(w.ocr_check == "agree" for w in p.words),
            "disagree": sum(w.ocr_check == "disagree" for w in p.words),
            "unchecked": sum(w.ocr_check is None for w in p.words),
            "settled_by_model": 0, "asked_model": 0,
            "match_text_layer": same, "differ_text_layer": differ, "no_text_layer": no_text,
            "graphics": noise,  # marks read from rules, boxes or pictures: left out
        })
    fields = {}
    for key, (page, box) in field_boxes.items():
        if not box:
            continue
        x0, y0, x1, y1 = box
        inside = [e for e in by_page.get(page, [])
                  if x0 <= (e["bbox"][0] + e["bbox"][2]) / 2 <= x1 and y0 <= (e["bbox"][1] + e["bbox"][3]) / 2 <= y1]
        if inside:
            fields[key] = [e["id"] for e in inside]
            for e in inside:
                words.setdefault(e["id"], e)
    return {"mode": "text_layer", "engines": ["text_layer", "tesseract", "rapidocr"], "image_model": None,
            "pages": summary, "words": sorted(words.values(), key=lambda w: (w["page"], w["bbox"][1], w["bbox"][0])),
            "fields": fields}


def write(path: Path, comparison: dict | None) -> None:
    if comparison is None:
        # A text-layer check stays valid while the file is the same (it is keyed by the file's
        # hash); an older scan comparison would describe another reading.
        try:
            if json.loads(path.read_text(encoding="utf-8")).get("mode") == "text_layer":
                return
        except (OSError, ValueError):
            pass
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(comparison, ensure_ascii=False), encoding="utf-8")
