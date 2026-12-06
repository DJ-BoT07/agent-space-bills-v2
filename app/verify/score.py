"""Field confidence = source x parse x grounding x corroboration (see design doc §6.7).

source:        1.0 text layer; OCR word confidence otherwise (min over the field's words)
parse:         1.0 clean; 0.7 when something had to be assumed (locale, 2-digit year, ...)
grounding:     1.0 exact match to printed words; 0.8 fuzzy numeric; 0 = not printed
corroboration: 1.0 a covering arithmetic check passes or two extractors agree;
               0.85 nothing covers the field; 0.5 a covering check fails / extractors disagree
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from app.pipeline.assemble import FieldRecord

UNCOVERED = 0.85
UNCOVERED_OCR = 0.80  # an OCR reading no check confirms never clears the 0.80 threshold on its own


def apply_scores(fields: dict[str, FieldRecord], corroboration: dict[str, float] | None = None) -> None:
    corroboration = corroboration or {}
    for key, rec in fields.items():
        verified_reading = rec.signals["source"] >= 1.0 or rec.signals.get("ocr_engines") == 1.0
        default = UNCOVERED if verified_reading else UNCOVERED_OCR
        rec.signals["corroboration"] = corroboration.get(key, default)
        score = Decimal("1")
        for name in ("source", "parse", "grounding", "corroboration"):  # ocr_engines is informational
            score *= Decimal(str(rec.signals[name]))
        if rec.value_text is None:
            score = Decimal("0")
        rec.confidence = score.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
