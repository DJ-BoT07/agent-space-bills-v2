"""Golden tests: extraction (no database) compared field by field with hand-written golden
files in tests/golden/. The bar is different per bill:

- text-layer bills that add up (01, 02, 03): every field correct
- the bill that does not add up (05): every field correct *as printed* and is_arithmetic_valid false
- the scan (04): OCR is allowed to miss or misread, but never silently: every wrong value must
  be flagged (low confidence or a review reason) and the document must need review
"""

import json
from pathlib import Path

import pytest

from app.eval import compare, summarise
from app.pipeline.extract import extract_file

ROOT = Path(__file__).resolve().parents[1]
SAMPLES, GOLDEN = ROOT / "samples", ROOT / "tests" / "golden"
pytestmark = pytest.mark.skipif(not SAMPLES.is_dir(), reason="samples/ not mounted")


def evaluate(stem: str, tmp_path) -> dict:
    golden = json.loads((GOLDEN / f"{stem}.json").read_text(encoding="utf-8"))
    result = extract_file(SAMPLES / f"{stem}.pdf", tmp_path).model_dump(mode="json")
    return summarise(stem, result, compare(result, golden))


@pytest.mark.parametrize("stem", ["01_grid_electricity_INR", "02_borderless_electricity_EUR", "03_multiunit_mobile_INR"])
def test_text_layer_bills_are_fully_correct(stem, tmp_path):
    s = evaluate(stem, tmp_path)
    assert s["errors"] == []
    assert s["is_arithmetic_valid"] is True and s["needs_review"] is False


def test_05_values_as_printed_and_flagged_invalid(tmp_path):
    s = evaluate("05_keyvalue_gas_CAD", tmp_path)
    assert s["errors"] == []  # includes is_arithmetic_valid == false
    assert s["needs_review"] is True


def test_04_scan_has_no_silent_wrong_values(tmp_path):
    s = evaluate("04_scanned_water_INR", tmp_path)
    assert s["silent"] == []
    assert s["needs_review"] is True
    assert s["correct"] >= s["fields"] // 2  # regression guard on OCR quality


# An unseen layout (not one of the brief's five, never used to write rules for): a two-account
# US bill with labels stacked over values, a sidebar beside the charges, a bare '$', 2-digit-year
# dates and a usage chart that restates the charges. Its bar: every field correct, nothing wrong
# left unflagged, and the bill reconciles.
def test_06_unseen_layout(tmp_path):
    stem = "06_sce_california_electric"
    golden = json.loads((GOLDEN / f"{stem}.json").read_text(encoding="utf-8"))
    result = extract_file(SAMPLES / f"{stem}.pdf", tmp_path).model_dump(mode="json")
    s = summarise(stem, result, compare(result, golden))
    assert s["silent"] == []
    assert s["errors"] == []
    assert s["is_arithmetic_valid"] is True
    # what still goes to review, and why: 2-digit years and a recipient found only by position
    reasons = result["review_reasons"]
    assert result["needs_review"] is True
    assert any(r.startswith("low_confidence:header.recipient_name") for r in reasons)
    # the usage chart on page 3 restates the charges: dropped, never counted twice
    assert "ledger_section_repeats_another:page3" in reasons
    checks = {c["name"]: c["passed"] for c in result["reconciliation"]["checks"]}
    assert checks["balance_forward"] is True and all(checks.values())
