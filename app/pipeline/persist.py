"""Store one document (header, lines, field confidence) in a single transaction.

Identity is the file's sha256: reprocessing the same bytes replaces the old rows.
"""

from __future__ import annotations

import uuid

from sqlalchemy import delete, select

from app.db import session_scope
from app.models import DocumentHeader, DocumentLineItem, FieldConfidence
from app.output.schema import DocumentResult
from app.pipeline.assemble import FieldRecord


def save_document(result: DocumentResult, fields: dict[str, FieldRecord], *, sha256: str, origin: str,
                  storage_path: str | None, result_path: str | None) -> uuid.UUID:
    h = result.header
    with session_scope() as s:
        old_id = s.scalar(select(DocumentHeader.id).where(DocumentHeader.file_sha256 == sha256))
        s.execute(delete(DocumentHeader).where(DocumentHeader.file_sha256 == sha256))
        s.flush()
        row = DocumentHeader(
            id=old_id,  # reprocessing keeps the document's id (links and the UI stay valid)
            source_file=result.source_file,
            file_sha256=sha256,
            document_number=h.document_number,
            document_date=h.document_date,
            issuer_name=h.issuer_name,
            issuer_id=h.issuer_id,
            recipient_name=h.recipient_name,
            recipient_id=h.recipient_id,
            base_unit=h.base_unit,
            declared_total=h.declared_total,
            adjustment_1=h.adjustment_1,
            adjustment_1_unit=h.adjustment_1_unit,
            adjustment_2=h.adjustment_2,
            adjustment_2_unit=h.adjustment_2_unit,
            adjustment_3=h.adjustment_3,
            adjustment_3_unit=h.adjustment_3_unit,
            total_tax_amount=h.total_tax_amount,
            is_arithmetic_valid=result.is_arithmetic_valid,
            needs_review=result.needs_review,
            review_reasons=result.review_reasons,
            origin=origin,
            storage_path=storage_path,
            result_path=result_path,
            billing_period_start=h.billing_period_start,
            billing_period_end=h.billing_period_end,
            due_date=h.due_date,
            adjustment_3_in_amount_due=result.adjustment_3_in_amount_due,
            reconciliation=result.reconciliation,
            extractors_used=result.extractors_used,
        )
        s.add(row)
        s.flush()
        line_ids: dict[int, int] = {}
        for li in result.line_items:
            item = DocumentLineItem(header_id=row.id, **li.model_dump())
            s.add(item)
            s.flush()
            line_ids[li.line_number] = item.id
        for rec in fields.values():
            s.add(FieldConfidence(
                header_id=row.id,
                line_item_id=line_ids.get(rec.line_number) if rec.line_number else None,
                field_name=rec.key,
                value_text=rec.value_text,
                confidence=rec.confidence,
                page=rec.page,
                bbox=rec.bbox,
                text_span=rec.text_span,
                extractor=rec.extractor,
                signals=rec.signals,
            ))
        return row.id


def find_header_id(sha256: str) -> uuid.UUID | None:
    with session_scope() as s:
        return s.scalar(select(DocumentHeader.id).where(DocumentHeader.file_sha256 == sha256))
