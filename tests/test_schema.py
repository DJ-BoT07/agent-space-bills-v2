"""Schema smoke tests. Run inside compose: docker compose run --rm api pytest -m integration"""

import pytest
from sqlalchemy import inspect

from app.pipeline.startup import discover


def test_discover_lists_supported_files_sorted(tmp_path):
    for name in ["b.pdf", "a.PNG", "notes.txt", "c.jpeg"]:
        (tmp_path / name).write_bytes(b"x")
    assert [p.name for p in discover(tmp_path)] == ["a.PNG", "b.pdf", "c.jpeg"]


def test_discover_missing_dir_is_empty(tmp_path):
    assert discover(tmp_path / "nope") == []


@pytest.mark.integration
def test_brief_columns_exist():
    from app.db import get_engine

    insp = inspect(get_engine())
    headers = {c["name"] for c in insp.get_columns("document_headers")}
    brief_header = {
        "id", "source_file", "document_number", "document_date", "issuer_name", "issuer_id",
        "recipient_name", "recipient_id", "base_unit", "declared_total",
        "adjustment_1", "adjustment_1_unit", "adjustment_2", "adjustment_2_unit",
        "adjustment_3", "adjustment_3_unit", "total_tax_amount",
        "is_arithmetic_valid", "needs_review", "review_reasons",
    }
    assert brief_header <= headers

    lines = {c["name"] for c in insp.get_columns("document_line_items")}
    brief_lines = {
        "header_id", "line_number", "line_description", "classification_code", "quantity",
        "unit_of_measure", "uom_as_printed", "unit_value", "line_total",
    }
    assert brief_lines <= lines


@pytest.mark.integration
def test_money_columns_are_numeric():
    from app.db import get_engine

    insp = inspect(get_engine())
    for table, cols in {
        "document_headers": ["declared_total", "adjustment_1", "adjustment_2", "adjustment_3", "total_tax_amount"],
        "document_line_items": ["quantity", "unit_value", "line_total"],
    }.items():
        types = {c["name"]: str(c["type"]) for c in insp.get_columns(table)}
        for col in cols:
            assert types[col].startswith("NUMERIC"), f"{table}.{col} is {types[col]}"
