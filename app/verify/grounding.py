"""Grounding: a proposed value must be the text of the words it cites.

For the heuristic extractor this holds by construction; the check matters for model
output, where a value that is not printed on the page is dropped to null.

Equality, not containment: '403.19' citing the printed word '1,403.19' fails. The only
partial match allowed is a date that is a delimited part of a word
('01.08.2026-31.10.2026'), and only when the caller asks for it.
"""

from __future__ import annotations

import re

from app.extractors.types import Cited
from app.layout.types import DocLayout, Word
from app.normalise.text import fold

_WS = re.compile(r"\s+")
_EDGE = ".,;:()[]"
# OCR look-alikes (after folding to lowercase), applied only to values containing digits
_FUZZY = str.maketrans({"o": "0", "i": "1", "l": "1", "s": "5"})


def _norm(text: str) -> str:
    return _WS.sub(" ", fold(text)).strip().strip(_EDGE).strip()


def ground(cited: Cited, doc: DocLayout, allow_part: bool = False) -> tuple[list[Word], float]:
    """Return (cited words, grounding score): 1.0 exact, 0.8 fuzzy numeric, 0.0 not printed."""
    if cited.value is None:
        return [], 0.0
    words = doc.words(cited.word_ids)
    if len(words) != len(cited.word_ids) or not words:
        return [], 0.0
    printed = _norm(" ".join(w.text for w in words))
    value = _norm(cited.value)
    if not value:
        return words, 0.0
    if value == printed:
        return words, 1.0
    if allow_part and re.search(rf"(?:^|[\s\-–/]){re.escape(value)}(?:$|[\s\-–/])", printed):
        return words, 1.0
    if any(c.isdigit() for c in value) and value.translate(_FUZZY) == printed.translate(_FUZZY):
        return words, 0.8
    return words, 0.0
