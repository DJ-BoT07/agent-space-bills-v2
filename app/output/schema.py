"""The result document. `DocumentResult` *is* results/<stem>.json and the API response.

Keys follow the brief's column names. Decimals serialise as plain strings ("1234.56"),
dates as YYYY-MM-DD, missing values as null (keys are never omitted).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field


class HeaderOut(BaseModel):
    document_number: str | None = None
    document_date: date | None = None
    issuer_name: str | None = None
    issuer_id: str | None = None
    recipient_name: str | None = None
    recipient_id: str | None = None
    base_unit: str | None = None
    declared_total: Decimal | None = None
    adjustment_1: Decimal | None = None
    adjustment_1_unit: str | None = None
    adjustment_2: Decimal | None = None
    adjustment_2_unit: str | None = None
    adjustment_3: Decimal | None = Decimal("0")
    adjustment_3_unit: str | None = None
    total_tax_amount: Decimal | None = Decimal("0")
    billing_period_start: date | None = None
    billing_period_end: date | None = None
    due_date: date | None = None


class LineItemOut(BaseModel):
    line_number: int
    line_description: str | None = None
    classification_code: str | None = None
    quantity: Decimal | None = None
    unit_of_measure: str | None = None
    uom_as_printed: str | None = None
    unit_value: Decimal | None = None
    line_total: Decimal | None = None


class Provenance(BaseModel):
    page: int | None = None
    bbox: list[float] | None = None
    text_span: str | None = None
    extractor: str | None = None


class DocumentResult(BaseModel):
    document: str
    source_file: str
    header: HeaderOut
    line_items: list[LineItemOut] = Field(default_factory=list)
    is_arithmetic_valid: bool = False
    needs_review: bool = True
    review_reasons: list[str] = Field(default_factory=list)
    confidence: dict[str, Decimal] = Field(default_factory=dict)
    provenance: dict[str, Provenance] = Field(default_factory=dict)
    reconciliation: dict | None = None
    adjustment_3_in_amount_due: bool | None = None
    extractors_used: list[str] = Field(default_factory=list)
    # what the model did when one was asked (provider, fields agreed / disagreed / only it found)
    model_check: dict | None = None
    notes: list[str] = Field(default_factory=list)  # informational, not review reasons
