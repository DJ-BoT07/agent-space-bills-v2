"""Regression tests for issues found in the phase-1 cross-model review (Antigravity)."""

from datetime import date
from decimal import Decimal

from app.extractors.heuristic.lexicon import load_lexicon
from app.extractors.heuristic.summary import _pairs, extract_summary
from app.extractors.types import CandidateDocument, Cited
from app.layout.lines import group_lines
from app.layout.types import DocLayout, PageLayout, Word
from app.normalise.dates import find_dates
from app.normalise.numbers import parse_number
from app.verify.grounding import ground


def words(*specs, y=100.0):
    """specs: (text, x0, x1) on one baseline."""
    return [Word(id=f"p1w{i}", page=1, text=t, x0=a, top=y, x1=b, bottom=y + 8, page_width=600, page_height=800)
            for i, (t, a, b) in enumerate(specs)]


def doc_of(ws):
    page = PageLayout(page=1, width=600, height=800, words=ws, lines=group_lines(ws, 1))
    return DocLayout("t.pdf", "x", [page])


def test_grounding_is_equality_not_containment():
    d = doc_of(words(("1,403.19", 500, 540)))
    assert ground(Cited("403.19", ["p1w0"]), d)[1] == 0.0
    assert ground(Cited("1,403.19", ["p1w0"]), d)[1] == 1.0


def test_grounding_rejects_missing_word_ids():
    d = doc_of(words(("12.40", 500, 540)))
    assert ground(Cited("12.40", ["p1w0", "p1w99"]), d)[1] == 0.0


def test_date_part_of_one_word_grounds_only_when_allowed():
    d = doc_of(words(("01.08.2026-31.10.2026", 100, 200)))
    end = Cited("31.10.2026", ["p1w0"])
    assert ground(end, d)[1] == 0.0
    assert ground(end, d, allow_part=True)[1] == 1.0
    assert find_dates("01.08.2026-31.10.2026")[1].value == date(2026, 10, 31)


def test_unbalanced_bracket_is_not_a_number():
    assert parse_number("(123.45", "en") is None
    assert parse_number("(123.45)", "en").value == Decimal("-123.45")


def test_indian_grouping():
    assert parse_number("1,23,456.78", "en").value == Decimal("123456.78")


def test_more_date_formats():
    assert find_dates("2026/11/25")[0].value == date(2026, 11, 25)
    assert find_dates("Nov 24, 26")[0].value == date(2026, 11, 24)


def test_two_label_amount_pairs_on_one_line():
    ws = words(("Total", 40, 70), ("taxes", 72, 100), ("19.00", 150, 180),
               ("Amount", 300, 340), ("due", 342, 360), ("119.00", 420, 460))
    pairs = _pairs(ws, "en")
    assert [(" ".join(w.text for w in lbl), amt.text) for lbl, amt in pairs] == [
        ("Total taxes", "19.00"), ("Amount due", "119.00")]
    d = doc_of(ws)
    cand = CandidateDocument(extractor="t", header={"currency": Cited("EUR", [])})
    extract_summary(d.pages[0].lines, cand, load_lexicon(), "en", n_lines=0)
    assert cand.declared_total.value == "119.00"
    assert cand.tax_total_printed.value == "19.00"


def test_subtotal_above_a_not_due_note_stays_a_subtotal():
    sub = words(("Current", 40, 80), ("charges", 82, 120), ("100.00", 420, 460), y=100)
    note = words(("Roaming", 40, 80), ("invoiced", 82, 120), ("separately", 122, 170), y=112)
    for i, w in enumerate(note):
        w.id = f"p1w{10 + i}"
    d = doc_of(sub + note)
    cand = CandidateDocument(extractor="t", header={"currency": Cited("EUR", [])})
    extract_summary(d.pages[0].lines, cand, load_lexicon(), "en", n_lines=0)
    assert [a.kind for a in cand.amounts] == ["subtotal"]


# --- phase 3-4 review ---------------------------------------------------------------

def test_repeated_separator_with_short_group_is_rejected():
    assert parse_number("1.059.05", "eu") is None  # would otherwise read as 105905
    assert parse_number("1.234.567", "eu").value == Decimal("1234567")


def test_ocr_merge_never_duplicates_a_word():
    from app.layout.ocr.run import merge_passes

    a = words(("12.75", 100, 140), ("484.50", 141, 180))
    for w in a:
        w.conf = 0.3
    b = words(("12.75484.50", 100, 180))
    b[0].conf = 0.9
    merged = merge_passes(a, b)
    assert len({w.id for w in merged}) == len(merged)


def test_eval_compares_ids_as_text():
    from app.eval import _same

    assert not _same("0048217", "48217", "document_number")
    assert _same("0", "0.00", "adjustment_3")


def test_text_layer_that_disagrees_with_the_image_is_not_trusted():
    from app.layout.quality import MIN_LAYER_OVERLAP, token_overlap

    claimed = words(("Amount", 10, 50), ("due", 52, 70), ("100.00", 200, 240))
    printed = words(("Amount", 10, 50), ("due", 52, 70), ("100.00", 200, 240))
    tampered = words(("Total", 10, 50), ("owed", 52, 70), ("900.00", 200, 240))
    assert token_overlap(claimed, printed) == 1.0
    assert token_overlap(tampered, printed) < MIN_LAYER_OVERLAP
