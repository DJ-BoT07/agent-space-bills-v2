"""Generalisation: bills in a layout none of the five samples use."""

from decimal import Decimal

from app.pipeline.extract import extract_file
from tests.fixtures.make_synthetic import make


def test_unseen_layout_code_after_price(tmp_path):
    r = extract_file(make(tmp_path / "synthetic_ok.pdf"), tmp_path / "cache")
    h = r.header
    assert h.document_number == "LU-88-20931"
    assert str(h.document_date) == "2026-12-31"
    assert h.base_unit == "USD"
    assert h.recipient_id == "7719-0042"
    assert [li.classification_code for li in r.line_items] == ["BSC-1", "W-T1", "W-T2", "SWF", None]
    assert r.line_items[1].line_description == "Water usage, tier 1"  # qty/rate did not leak into it
    assert r.line_items[1].quantity == Decimal("8") and r.line_items[1].unit_of_measure == "KL"
    assert r.line_items[4].line_total == Decimal("-2.00")
    assert h.total_tax_amount == Decimal("6.08")
    assert h.adjustment_2 == Decimal("-61.20")
    assert r.is_arithmetic_valid is True
    assert r.needs_review is False, r.review_reasons


def test_unseen_layout_wrong_total_is_flagged(tmp_path):
    r = extract_file(make(tmp_path / "synthetic_bad.pdf", amount_due="89.83"), tmp_path / "cache")
    assert r.header.declared_total == Decimal("89.83")  # kept as printed
    assert r.is_arithmetic_valid is False and r.needs_review is True


def test_ledger_layout_with_bare_dollar_and_sidebar(tmp_path):
    from tests.fixtures.make_synthetic import make_ledger

    r = extract_file(make_ledger(tmp_path / "ledger.pdf"), tmp_path / "cache")
    h = r.header
    assert h.issuer_name == "Northern Lights Energy"
    assert h.recipient_name == "ALEX MORGAN"
    assert h.recipient_id == "4410-778-21"
    assert h.base_unit == "CAD"  # bare '$' + a Canadian postcode, never assumed USD
    assert str(h.document_date) == "2026-03-15"  # 02/27/26 proves month-first
    assert h.adjustment_1 == Decimal("210.40") and h.adjustment_2 == Decimal("-210.40")
    assert h.total_tax_amount == Decimal("4.45")
    assert [li.line_description for li in r.line_items] == [
        "Energy block 1", "Energy block 2 (use above 600 kWh)", "Basic charge", "Rider credit"]
    assert [li.line_total for li in r.line_items] == [Decimal("51.00"), Decimal("27.50"), Decimal("12.00"), Decimal("-1.50")]
    assert r.line_items[2].unit_of_measure == "DAY" and r.line_items[2].unit_value == Decimal("0.4000")
    assert r.line_items[3].quantity is None and r.line_items[3].unit_value is None  # null, not 0 or 1
    assert r.is_arithmetic_valid is True, r.review_reasons
    assert not any("$40.00" in x or "delivery" in x for x in [li.line_description for li in r.line_items])
    # the recipient was found only by its position above the address: it must go to review
    assert r.needs_review and any(x.startswith("low_confidence:header.recipient_name") for x in r.review_reasons)


def test_ledger_layout_wrong_total_is_flagged(tmp_path):
    from tests.fixtures.make_synthetic import make_ledger

    r = extract_file(make_ledger(tmp_path / "ledger_bad.pdf", amount_due="94.45"), tmp_path / "cache")
    assert r.header.declared_total == Decimal("94.45")
    assert r.is_arithmetic_valid is False and r.needs_review is True
