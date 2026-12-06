"""The second OCR engine as a cross-check: agreement trusts, disagreement refuses."""

from decimal import Decimal

from app.extractors.types import Cited
from app.layout.lines import group_lines
from app.layout.ocr.rapid_engine import _contains, cross_check
from app.layout.types import DocLayout, PageLayout, Word
from app.pipeline.assemble import Assembler
from app.extractors.types import CandidateDocument


def word(text, x0, x1, conf, wid="p1w0", alts=None):
    return Word(id=wid, page=1, text=text, x0=x0, top=100, x1=x1, bottom=120, page_width=1000,
                page_height=1400, conf=conf, source="ocr", alts=alts or [])


def test_contains_respects_number_boundaries():
    assert _contains("540.75", "540.75")
    assert _contains("2tip187.5000", "187.5000")  # RapidOCR glues words together
    assert not _contains("1,403.19", "403.19")  # part of a longer number
    assert not _contains("1403.19", "403.19")
    assert _contains("wtr-d", "wtr-d")


def test_cross_check_picks_the_reading_both_engines_share():
    w = word("540,79", 500, 560, 0.53, alts=[("540.75", 0.28)])
    counts = cross_check([w], [(490, 95, 570, 125, "540.75", 0.99)])
    assert counts["agree"] == 1
    assert w.text == "540.75" and w.ocr_check == "agree" and w.conf == 0.99


def test_cross_check_marks_disagreement_and_no_evidence():
    w = word("144.35", 500, 560, 0.65)
    far = word("16.25", 900, 950, 0.95, wid="p1w1")
    counts = cross_check([w, far], [(490, 95, 570, 125, "145.35", 0.83)])
    assert w.ocr_check == "disagree" and w.text == "144.35"  # never replaced by the other engine alone
    assert far.ocr_check is None and counts["unchecked"] == 1


def _assemble(w):
    page = PageLayout(page=1, width=1000, height=1400, words=[w], lines=group_lines([w], 1), source="ocr")
    doc = DocLayout("t.pdf", "x", [page])
    return Assembler(doc, CandidateDocument(extractor="t"))


def test_agreed_low_confidence_number_is_trusted_and_disagreed_one_refused():
    agreed = word("22.50", 500, 560, 0.60)
    agreed.ocr_check = "agree"
    a = _assemble(agreed)
    assert a.number("line_items[1].line_total", Cited("22.50", ["p1w0"])) == Decimal("22.50")
    assert a.fields["line_items[1].line_total"].signals["ocr_engines"] == 1.0

    disagreed = word("375.00", 500, 560, 0.82)
    disagreed.ocr_check = "disagree"
    b = _assemble(disagreed)
    assert b.number("line_items[1].line_total", Cited("375.00", ["p1w0"])) is None
    assert any(r.startswith("ocr_engines_disagree") for r in b.reasons)
