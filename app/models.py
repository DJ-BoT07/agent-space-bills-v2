"""ORM models. The schema itself lives in migrations/versions (Alembic); keep both in step.

Brief column names (document_headers, document_line_items) are used exactly as given.
Money and quantities are NUMERIC with no fixed scale, so every printed decimal is kept.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CHAR,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

UNIT_CODES = ("KWH", "KW", "KL", "M3", "GB", "MIN", "SMS", "MONTH", "DAY", "TRIP", "EA")
RUN_STATUSES = ("started", "layout_done", "extracted", "done", "failed")


class Base(DeclarativeBase):
    pass


class DocumentHeader(Base):
    __tablename__ = "document_headers"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    source_file: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    file_sha256: Mapped[str] = mapped_column(Text, nullable=False, unique=True)

    # --- brief columns (all nullable except source_file: null over a guess) ---
    document_number: Mapped[str | None] = mapped_column(Text)
    document_date: Mapped[date | None] = mapped_column(Date)
    issuer_name: Mapped[str | None] = mapped_column(Text)
    issuer_id: Mapped[str | None] = mapped_column(Text)
    recipient_name: Mapped[str | None] = mapped_column(Text)
    recipient_id: Mapped[str | None] = mapped_column(Text)
    base_unit: Mapped[str | None] = mapped_column(CHAR(3))
    declared_total: Mapped[Decimal | None] = mapped_column(Numeric)
    adjustment_1: Mapped[Decimal | None] = mapped_column(Numeric)
    adjustment_1_unit: Mapped[str | None] = mapped_column(CHAR(3))
    adjustment_2: Mapped[Decimal | None] = mapped_column(Numeric)
    adjustment_2_unit: Mapped[str | None] = mapped_column(CHAR(3))
    adjustment_3: Mapped[Decimal | None] = mapped_column(Numeric)
    adjustment_3_unit: Mapped[str | None] = mapped_column(CHAR(3))
    # Nullable on purpose: the app writes 0 when the bill shows no tax, null when a tax is unreadable.
    total_tax_amount: Mapped[Decimal | None] = mapped_column(Numeric)
    is_arithmetic_valid: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    needs_review: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    review_reasons: Mapped[list] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )

    # --- our additions ---
    origin: Mapped[str] = mapped_column(Text, nullable=False, default="samples")
    storage_path: Mapped[str | None] = mapped_column(Text)
    result_path: Mapped[str | None] = mapped_column(Text)
    billing_period_start: Mapped[date | None] = mapped_column(Date)
    billing_period_end: Mapped[date | None] = mapped_column(Date)
    due_date: Mapped[date | None] = mapped_column(Date)
    adjustment_3_in_amount_due: Mapped[bool | None] = mapped_column(Boolean)
    reconciliation: Mapped[dict | None] = mapped_column(JSONB)
    extractors_used: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    line_items: Mapped[list["DocumentLineItem"]] = relationship(
        back_populates="header",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="DocumentLineItem.line_number",
    )
    confidences: Mapped[list["FieldConfidence"]] = relationship(
        back_populates="header", cascade="all, delete-orphan", passive_deletes=True
    )


class DocumentLineItem(Base):
    __tablename__ = "document_line_items"
    __table_args__ = (
        UniqueConstraint("header_id", "line_number"),
        CheckConstraint(
            "unit_of_measure IS NULL OR unit_of_measure IN ("
            + ", ".join(f"'{u}'" for u in UNIT_CODES)
            + ")",
            name="ck_line_items_unit_code",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    header_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("document_headers.id", ondelete="CASCADE"),
        nullable=False,
    )
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    line_description: Mapped[str | None] = mapped_column(Text)
    classification_code: Mapped[str | None] = mapped_column(Text)
    quantity: Mapped[Decimal | None] = mapped_column(Numeric)
    unit_of_measure: Mapped[str | None] = mapped_column(Text)
    uom_as_printed: Mapped[str | None] = mapped_column(Text)
    unit_value: Mapped[Decimal | None] = mapped_column(Numeric)
    # Nullable: an unreadable OCR amount is stored null and forces review.
    line_total: Mapped[Decimal | None] = mapped_column(Numeric)

    header: Mapped[DocumentHeader] = relationship(back_populates="line_items")


class FieldConfidence(Base):
    __tablename__ = "field_confidence"
    __table_args__ = (
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="ck_field_confidence_range"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    header_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("document_headers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    line_item_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("document_line_items.id", ondelete="CASCADE")
    )
    field_name: Mapped[str] = mapped_column(Text, nullable=False)
    value_text: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[Decimal] = mapped_column(Numeric(4, 3), nullable=False)
    page: Mapped[int | None] = mapped_column(Integer)
    bbox: Mapped[list | None] = mapped_column(JSONB)
    text_span: Mapped[str | None] = mapped_column(Text)
    extractor: Mapped[str | None] = mapped_column(Text)
    signals: Mapped[dict | None] = mapped_column(JSONB)

    header: Mapped[DocumentHeader] = relationship(back_populates="confidences")


class ProcessingRun(Base):
    __tablename__ = "processing_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN (" + ", ".join(f"'{s}'" for s in RUN_STATUSES) + ")",
            name="ck_processing_runs_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    source_file: Mapped[str] = mapped_column(Text, nullable=False)
    file_sha256: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    origin: Mapped[str] = mapped_column(Text, nullable=False, default="samples")
    storage_path: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="started")
    providers_tried: Mapped[list] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
