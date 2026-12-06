"""Behaviour tests for the heuristic extractor + assembler on the sample bills.

They pin the traps the brief cares about (subtotals are not lines, EU number format,
no invented codes, amounts outside the amount due). Field-by-field accuracy is measured
separately by the golden tests (phase 4).
"""

from decimal import Decimal
from pathlib import Path

import pytest

from app.extractors.heuristic import HeuristicExtractor
from app.extractors.types import Cited
from app.layout.build import build_layout
from app.pipeline.assemble import Assembler
from app.verify.grounding import ground

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
pytestmark = pytest.mark.skipif(not SAMPLES.is_dir(), reason="samples/ not mounted")


def run(name: str, tmp_path):
    doc = build_layout(SAMPLES / name, "test", "pdf", tmp_path)
    cand = HeuristicExtractor().extract(doc)
    return doc, cand, Assembler(doc, cand).assemble()


def test_01_running_subtotals_are_not_line_items(tmp_path):
    _, cand, asm = run("01_grid_electricity_INR.pdf", tmp_path)
    assert len(asm.lines) == 17
    assert [li.line_number for li in asm.lines] == list(range(1, 18))
    assert all("forward" not in (li.line_description or "").lower() for li in asm.lines)
    kinds = [a.kind for a in cand.amounts if a.kind == "subtotal_running"]
    assert kinds == ["subtotal_running", "subtotal_running"]


def test_01_credit_without_rate_has_null_qty(tmp_path):
    _, _, asm = run("01_grid_electricity_INR.pdf", tmp_path)
    rebate = asm.lines[8]
    assert rebate.classification_code == "TOD-O"
    assert rebate.quantity is None and rebate.unit_of_measure is None and rebate.unit_value is None
    assert rebate.line_total == Decimal("-45.00")


def test_01_levy_is_tax_and_cess_stays_a_line(tmp_path):
    _, _, asm = run("01_grid_electricity_INR.pdf", tmp_path)
    assert asm.header.total_tax_amount == Decimal("763.16")
    assert any(li.classification_code == "PC-1" for li in asm.lines)
    assert asm.header.base_unit == "INR"
    assert asm.header.adjustment_2 == Decimal("-2000.00")


def test_02_european_numbers_and_no_invented_code(tmp_path):
    _, _, asm = run("02_borderless_electricity_EUR.pdf", tmp_path)
    assert asm.lines[1].quantity == Decimal("1287")
    assert asm.lines[1].unit_value == Decimal("0.3125")
    assert asm.lines[4].classification_code is None  # line 5 prints no code
    assert asm.lines[0].unit_of_measure == "MONTH"
    assert "Network fee" in asm.lines[3].line_description  # wrapped description joined
    assert asm.header.declared_total == Decimal("691.10")
    assert str(asm.header.document_date) == "2026-11-24"


def test_03_foreign_roaming_is_adjustment_3_outside_amount_due(tmp_path):
    _, _, asm = run("03_multiunit_mobile_INR.pdf", tmp_path)
    assert asm.header.adjustment_3 == Decimal("18.40")
    assert asm.header.adjustment_3_unit == "USD"
    assert asm.adjustment_3_in_amount_due is False
    assert asm.lines[1].quantity == Decimal("2.6")  # the line's own quantity, not the 12.6 GB usage
    assert asm.header.recipient_id == "BW-4471902"  # account, not the mobile number


def test_05_cards_become_lines_and_taxes_are_summed(tmp_path):
    _, cand, asm = run("05_keyvalue_gas_CAD.pdf", tmp_path)
    assert cand.layout_kind == "cards"
    assert [li.classification_code for li in asm.lines] == ["GN-R1", "DIST", "TRP", "FIX", "CR-EQ"]
    assert asm.lines[4].line_total == Decimal("-12.00")
    assert asm.header.total_tax_amount == Decimal("21.33")  # GST 7.12 + QST 14.21
    assert asm.tax_total_printed == Decimal("21.33")
    assert asm.header.declared_total == Decimal("187.81")  # as printed, even though it does not add up


def test_04_scan_is_read_by_ocr_and_flagged_not_guessed(tmp_path):
    doc, cand, asm = run("04_scanned_water_INR.pdf", tmp_path)
    assert doc.pages[0].source == "ocr"
    assert len(asm.lines) >= 5  # most rows survive OCR
    # the watermarked amount due is never invented, and an unreadable payment is not counted as 0
    assert asm.header.declared_total is None
    assert asm.header.adjustment_2 is None and "header.adjustment_2" in asm.unreadable
    # doubtful OCR numbers became null with a reason (engines disagree, or too low confidence)
    assert any(r.startswith(("ocr_engines_disagree", "unreadable_low_ocr_confidence")) for r in asm.reasons)


def test_grounding_rejects_a_value_that_is_not_printed(tmp_path):
    doc, cand, _ = run("02_borderless_electricity_EUR.pdf", tmp_path)
    real = cand.lines[1].total
    assert ground(real, doc)[1] == 1.0
    fake = Cited("403,19", real.word_ids)  # a shifted digit, citing the real word
    assert ground(fake, doc)[1] == 0.0
