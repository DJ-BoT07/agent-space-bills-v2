"""Initial schema: headers, line items, field confidence, processing runs.

Brief column names are kept exactly. Money and quantities are NUMERIC (no float anywhere).

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-06
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None

UNIT_CODES = ("KWH", "KW", "KL", "M3", "GB", "MIN", "SMS", "MONTH", "DAY", "TRIP", "EA")
RUN_STATUSES = ("started", "layout_done", "extracted", "done", "failed")


def _in_list(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


def upgrade() -> None:
    op.create_table(
        "document_headers",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("source_file", sa.Text, nullable=False),
        sa.Column("file_sha256", sa.Text, nullable=False, unique=True),
        # brief columns
        sa.Column("document_number", sa.Text),
        sa.Column("document_date", sa.Date),
        sa.Column("issuer_name", sa.Text),
        sa.Column("issuer_id", sa.Text),
        sa.Column("recipient_name", sa.Text),
        sa.Column("recipient_id", sa.Text),
        sa.Column("base_unit", sa.CHAR(3)),
        sa.Column("declared_total", sa.Numeric),
        sa.Column("adjustment_1", sa.Numeric),
        sa.Column("adjustment_1_unit", sa.CHAR(3)),
        sa.Column("adjustment_2", sa.Numeric),
        sa.Column("adjustment_2_unit", sa.CHAR(3)),
        sa.Column("adjustment_3", sa.Numeric),
        sa.Column("adjustment_3_unit", sa.CHAR(3)),
        sa.Column("total_tax_amount", sa.Numeric),
        sa.Column("is_arithmetic_valid", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("needs_review", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("review_reasons", pg.JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        # our additions
        sa.Column("origin", sa.Text, nullable=False, server_default="samples"),
        sa.Column("storage_path", sa.Text),
        sa.Column("result_path", sa.Text),
        sa.Column("billing_period_start", sa.Date),
        sa.Column("billing_period_end", sa.Date),
        sa.Column("due_date", sa.Date),
        sa.Column("adjustment_3_in_amount_due", sa.Boolean),
        sa.Column("reconciliation", pg.JSONB),
        sa.Column("extractors_used", pg.ARRAY(sa.Text)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_document_headers_source_file", "document_headers", ["source_file"])

    op.create_table(
        "document_line_items",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column(
            "header_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("document_headers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("line_number", sa.Integer, nullable=False),
        sa.Column("line_description", sa.Text),
        sa.Column("classification_code", sa.Text),
        sa.Column("quantity", sa.Numeric),
        sa.Column("unit_of_measure", sa.Text),
        sa.Column("uom_as_printed", sa.Text),
        sa.Column("unit_value", sa.Numeric),
        sa.Column("line_total", sa.Numeric),
        sa.UniqueConstraint("header_id", "line_number", name="uq_line_items_header_line"),
        sa.CheckConstraint(
            "unit_of_measure IS NULL OR " + _in_list("unit_of_measure", UNIT_CODES),
            name="ck_line_items_unit_code",
        ),
    )

    op.create_table(
        "field_confidence",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column(
            "header_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("document_headers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "line_item_id",
            sa.BigInteger,
            sa.ForeignKey("document_line_items.id", ondelete="CASCADE"),
        ),
        sa.Column("field_name", sa.Text, nullable=False),
        sa.Column("value_text", sa.Text),
        sa.Column("confidence", sa.Numeric(4, 3), nullable=False),
        sa.Column("page", sa.Integer),
        sa.Column("bbox", pg.JSONB),
        sa.Column("text_span", sa.Text),
        sa.Column("extractor", sa.Text),
        sa.Column("signals", pg.JSONB),
        sa.CheckConstraint("confidence >= 0 AND confidence <= 1", name="ck_field_confidence_range"),
    )
    op.create_index("ix_field_confidence_header_id", "field_confidence", ["header_id"])

    op.create_table(
        "processing_runs",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("source_file", sa.Text, nullable=False),
        sa.Column("file_sha256", sa.Text, nullable=False),
        sa.Column("origin", sa.Text, nullable=False, server_default="samples"),
        sa.Column("storage_path", sa.Text),
        sa.Column("status", sa.Text, nullable=False, server_default="started"),
        sa.Column("providers_tried", pg.JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("error", sa.Text),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(_in_list("status", RUN_STATUSES), name="ck_processing_runs_status"),
    )
    op.create_index("ix_processing_runs_file_sha256", "processing_runs", ["file_sha256"])


def downgrade() -> None:
    op.drop_table("processing_runs")
    op.drop_table("field_confidence")
    op.drop_table("document_line_items")
    op.drop_table("document_headers")
