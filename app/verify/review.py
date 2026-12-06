"""The review decision: needs_review is true when anything failed, was assumed, is missing,
or scored below REVIEW_THRESHOLD. A clean result has no reasons at all."""

from __future__ import annotations

from decimal import Decimal

from app.pipeline.assemble import Assembled

REQUIRED_HEADER = ("document_number", "document_date", "issuer_name", "recipient_id", "base_unit", "declared_total")


def review_reasons(asm: Assembled, recon_reasons: list[str], threshold: Decimal) -> list[str]:
    reasons = list(asm.reasons) + list(recon_reasons)
    for col in REQUIRED_HEADER:
        if getattr(asm.header, col) is None and not any(r.endswith(col) for r in reasons):
            reasons.append(f"missing:{col}")
    if not asm.lines:
        reasons.append("no_line_items")
    for key, rec in sorted(asm.fields.items()):
        if rec.value_text is not None and rec.confidence < threshold:
            reasons.append(f"low_confidence:{key}={rec.confidence}")
    return list(dict.fromkeys(reasons))  # de-duplicated, order kept
