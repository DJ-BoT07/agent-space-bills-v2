"""A model that reads images as a third reader of the words the two OCR engines disputed.

Tesseract and RapidOCR sometimes read the same spot differently ('6,632.88' vs '6,632.86');
such words are marked 'disagree' and the assembler refuses numbers made of them. On request,
the page image goes to a model that reads images, with each disputed word marked by its line
and position, and the model copies what is printed there (or says null).

Its reading is used only when it *sides with one engine*:

  - it equals one of Tesseract's readings of the box (either pass), or
  - it is printed in RapidOCR's text around the box and resembles a Tesseract reading of it
    (same spot, so a reading of the neighbouring number is not taken).

Two independent readers then agree on the characters, the same evidence the OCR cross-check
already trusts. A reading neither engine produced is never used: the word stays disputed and
its value stays null. The model never sees the engines' readings, so it cannot copy them.
"""

from __future__ import annotations

import base64
import io
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from app.layout.ocr.rapid_engine import _contains, _norm
from app.layout.types import DocLayout, PageLayout, Word

MAX_WORDS_PER_PAGE = 150  # one request per page; a free tier's tokens per minute stay in reach
MAX_IMAGE_SIDE = 2048
SIMILAR = 0.6  # a reading taken from RapidOCR's line must resemble Tesseract's reading of the box

SYSTEM = """You read a scanned bill. Some words on the page are marked like [[p1w57]] in the
text below, with their position on the page. For each marked word, look at the image at that
position and copy EXACTLY the characters printed there: the same digits, separators, letters
and case. One word only (no spaces). Never correct, compute, complete or guess. If you cannot
read it with certainty, answer null. Answer with JSON only."""

SCHEMA = {
    "type": "object",
    "properties": {"words": {"type": "array", "items": {"type": "object", "properties": {
        "id": {"type": "string"}, "text": {"type": ["string", "null"]}}, "required": ["id", "text"]}}},
    "required": ["words"],
}


@dataclass
class VisionOutcome:
    asked: int = 0
    sided: int = 0  # the model's reading matched one engine: the word is now agreed
    no_match: int = 0  # it read something neither engine read: ignored
    unread: int = 0  # it said null or left the word out
    notes: list[str] = field(default_factory=list)


def disputed(page: PageLayout) -> list[Word]:
    words = [w for w in page.words if w.ocr_check == "disagree"]
    # numbers first: those are what the assembler refuses
    words.sort(key=lambda w: (not any(c.isdigit() for c in w.text), w.top, w.x0))
    return words[:MAX_WORDS_PER_PAGE]


def prompt_for(page: PageLayout, words: list[Word]) -> str:
    """Lines holding a disputed word, the word replaced by its marker (the engines' readings of
    it are not shown), then each marker's position as a fraction of the page."""
    ids = {w.id for w in words}
    rows = []
    for ln in page.lines:
        if any(w.id in ids for w in ln.words):
            rows.append(" ".join(f"[[{w.id}]]" if w.id in ids else w.text for w in ln.words))
    where = [f"{w.id}: x {w.bbox[0]:.2f}-{w.bbox[2]:.2f}, y {w.bbox[1]:.2f}-{w.bbox[3]:.2f}" for w in words]
    return ("Lines of the bill with the marked words:\n" + "\n".join(rows)
            + "\n\nPosition of each marked word (fraction of page width x, height y, from the top left):\n"
            + "\n".join(where)
            + '\n\nAnswer {"words": [{"id": "<id>", "text": "<exactly as printed, or null>"}, ...]} '
              "with one entry per marked word.")


def image_url(page: PageLayout) -> str:
    from PIL import Image

    img = Image.open(page.image_path)
    img.load()
    img = img.convert("L") if img.mode not in ("L", "RGB") else img
    scale = MAX_IMAGE_SIDE / max(img.size)
    if scale < 1:
        img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=92)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def side_with_engine(w: Word, reading: str) -> str | None:
    """The word's text if the model's reading matches one engine's reading of it, else None."""
    target = _norm(reading)
    if len(target) < 2 or re.search(r"\s", reading.strip()):
        return None
    tesseract = [w.text] + [t for t, _ in w.alts]
    for t in tesseract:
        if _norm(t) == target:
            return t  # Tesseract's own characters
    if any(_contains(_norm(line), target) for line in w.ocr_other):
        if max(SequenceMatcher(None, _norm(t), target).ratio() for t in tesseract) >= SIMILAR:
            return reading.strip().strip(";:")  # RapidOCR's characters, read at this spot
    return None


def resolve_disputes(doc: DocLayout, provider, timeout_s: float) -> VisionOutcome:
    """Ask `provider` (with extract_json_with_images) about each page's disputed words; mark the
    ones it settles as agreed, in place. Raises the provider's errors."""
    out = VisionOutcome()
    label = f"vision:{getattr(provider, 'model', provider.name)}"
    for page in doc.pages:
        words = disputed(page)
        if not words or page.image_path is None:
            continue
        data = provider.extract_json_with_images(SYSTEM, prompt_for(page, words), [image_url(page)],
                                                 SCHEMA, timeout_s)
        answers = {}
        for a in (data or {}).get("words") or []:
            if isinstance(a, dict) and isinstance(a.get("id"), str):
                answers[a["id"]] = a.get("text")
        sided = 0
        for w in words:
            reading = answers.get(w.id)
            w.ocr_vision = reading.strip() if isinstance(reading, str) else ""
            if not isinstance(reading, str) or not reading.strip():
                out.unread += 1
                continue
            text = side_with_engine(w, reading)
            if text is None:
                out.no_match += 1
                continue
            w.conf = next((c for t, c in w.alts if t == text), w.conf)  # the confidence of the reading kept
            w.text, w.ocr_check, w.ocr_check_by = text, "agree", label
            sided += 1
        out.asked += len(words)
        out.sided += sided
        page.quality_flags.append(f"ocr_disputes_settled_by_model_{sided}_of_{len(words)}")
    return out
