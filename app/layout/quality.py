"""Decide per page whether the text layer can be trusted, or the page must be OCR'd."""

from __future__ import annotations

from app.layout.types import Word

MIN_CHARS = 20
MAX_GARBAGE_RATIO = 0.30


def token_overlap(a: list[Word], b: list[Word]) -> float:
    """Jaccard overlap of the alphanumeric tokens two readings of the same page produce."""
    def toks(ws: list[Word]) -> set[str]:
        return {"".join(ch for ch in w.text.lower() if ch.isalnum()) for w in ws} - {""}
    ta, tb = toks(a), toks(b)
    return len(ta & tb) / len(ta | tb) if ta | tb else 1.0


MIN_LAYER_OVERLAP = 0.6


def text_layer_flags(words: list[Word]) -> list[str]:
    """Empty list = usable. Otherwise the reasons the page should go to OCR."""
    text = "".join(w.text for w in words)
    if len(text) < MIN_CHARS:
        return ["no_text_layer"]
    garbage = text.count("(cid:") * 5 + sum(
        1 for c in text if (not c.isprintable()) or c == "�"
    )
    if garbage / max(len(text), 1) > MAX_GARBAGE_RATIO:
        return ["text_layer_garbled"]
    return []
