"""Header rules on synthetic layouts: a name must look like a name, and a name chosen only by
its position on the page is scored for review."""

import pytest

from app.extractors.heuristic.header import extract_header, name_rejection
from app.extractors.heuristic.lexicon import load_lexicon
from app.layout.lines import group_lines
from app.layout.types import DocLayout, PageLayout, Word
from app.pipeline.assemble import Assembler
from app.extractors.types import CandidateDocument

W, H = 612.0, 792.0
LEX = load_lexicon()


def page_of(rows: list[tuple[float, float, str, float]]) -> DocLayout:
    """rows: (x0, top, text, font size). Words are laid out left to right from x0."""
    words, i = [], 0
    for x0, top, text, size in rows:
        x = x0
        for t in text.split():
            words.append(Word(id=f"p1w{i}", page=1, text=t, x0=x, top=top, x1=x + 5.5 * len(t),
                              bottom=top + size, page_width=W, page_height=H, size=size))
            x += 5.5 * len(t) + 3
            i += 1
    page = PageLayout(page=1, width=W, height=H, words=words)
    page.lines = group_lines(words, 1)
    return DocLayout(source_file="t.pdf", sha256="t", pages=[page])


def words_of(text: str) -> list[Word]:
    return page_of([(40, 100, text, 9)]).pages[0].words


@pytest.mark.parametrize("text,why", [
    ("Page 1 of 8", "page_label"),
    ("Amount due $451.25", "amount"),
    ("Total amount you owe", "summary_label"),
    ("Previous Balance", "summary_label"),
    ("09/12/19", "no_letters"),
    ("24 Nov 2026", "date"),
    ("Account 123-456", "field_label"),
    ("2-00-000-0000", "no_letters"),
    ("Customer", "label_only"),
    ("Bill to:", "label_only"),
    ("Southern California Edison", None),
    ("Gaz Boreal Inc.", None),
    ("Mr. Sanjay Kulkarni", None),
])
def test_name_rejection(text, why):
    assert name_rejection(words_of(text), LEX) == why


def test_page_label_after_a_customer_label_is_not_the_recipient():
    doc = page_of([
        (420, 40, "VALUED CUSTOMER / Page 1 of 8", 9),
        (40, 600, "Make your check payable to Northwind Energy Cooperative.", 9),
        (60, 680, "VALUED CUSTOMER", 9),
        (60, 690, "17 HARBOR RD", 9),
        (60, 700, "SPRINGFIELD, IL 62701", 9),
    ])
    notes: list[str] = []
    h = extract_header(doc, LEX, notes)
    assert h["recipient_name"].value == "VALUED CUSTOMER"
    assert h["recipient_name"].positional  # found by the address block, not a label
    assert h["issuer_name"].value == "Northwind Energy Cooperative"
    assert not h["issuer_name"].positional


def test_largest_font_amount_is_never_the_issuer():
    doc = page_of([
        (40, 40, "Your electricity bill", 12),
        (400, 60, "Amount due $451.25", 16),
        (40, 120, "Account 123-456", 9),
    ])
    notes: list[str] = []
    h = extract_header(doc, LEX, notes)
    assert h["issuer_name"].value != "Amount due $451.25"


def test_rejections_are_reported_only_when_nothing_better_was_found():
    doc = page_of([(400, 60, "Amount due $451.25", 16), (40, 120, "Account 123-456", 9)])
    notes: list[str] = []
    h = extract_header(doc, LEX, notes)
    assert not h["issuer_name"]
    assert any(n.startswith("rejected_header_value:issuer_name:amount") for n in notes)


def test_positional_name_scores_below_the_review_threshold():
    doc = page_of([(60, 680, "VALUED CUSTOMER", 9), (60, 690, "17 HARBOR RD", 9), (60, 700, "SPRINGFIELD, IL 62701", 9)])
    cand = CandidateDocument(extractor="heuristic", header=extract_header(doc, LEX, []))
    asm = Assembler(doc, cand).assemble()
    from app.verify.score import apply_scores
    apply_scores(asm.fields)
    assert asm.header.recipient_name == "VALUED CUSTOMER"
    assert asm.fields["header.recipient_name"].confidence < 0.80


def test_label_stacked_over_its_value():
    doc = page_of([
        (40, 110, "Customer Account", 9), (180, 110, "Date bill prepared", 9),
        (40, 121, "2-00-000-0000", 9), (180, 121, "09/12/19", 9),
    ])
    h = extract_header(doc, LEX, [])
    assert h["recipient_id"].value == "2-00-000-0000"
    assert h["document_date"].value == "09/12/19"


def test_a_table_header_row_over_its_value_row():
    # header cells over value cells with padding between them (the value row 2.25x the text
    # height below), and a value wider than its label
    doc = page_of([
        (40, 283, "Billing period", 8), (180, 283, "Previous reading date", 8),
        (330, 283, "Issue date", 8), (440, 283, "Due date", 8),
        (40, 309, "01 Nov 2026 – 30 Nov 2026", 8), (190, 309, "31 Oct 2026", 8),
        (335, 309, "02 Dec 2026", 8), (445, 309, "18 Dec 2026", 8),
    ])
    h = extract_header(doc, LEX, [])
    assert h["billing_period_start"].value == "01 Nov 2026"
    assert h["billing_period_end"].value == "30 Nov 2026"
    assert h["document_date"].value == "02 Dec 2026"  # 'Issue date', not the reading date
    assert h["due_date"].value == "18 Dec 2026"


def test_a_value_far_below_its_label_is_not_taken():
    # a date three text heights under a label is another block, not the label's value
    doc = page_of([(40, 100, "Issue date", 8), (40, 160, "02 Dec 2026", 8)])
    assert extract_header(doc, LEX, [])["document_date"].value is None


def test_customer_service_is_not_a_customer_label():
    # 'call Customer Service' in a footer: 'Service' is not the customer's name
    doc = page_of([
        (40, 40, "Your invoice", 12),
        (40, 700, "For questions regarding your invoice please call Customer Service", 8),
        (40, 712, "or contact customer care. Service client: 1-800-000-0000", 8),
    ])
    h = extract_header(doc, LEX, [])
    assert h["recipient_name"].value not in ("Service", "care.", "care", "1-800-000-0000")


def test_a_line_of_only_separator_marks_does_not_crash():
    # OCR of a screenshot often reads stray rules or icons as '|' or '·' on a line of their own
    doc = page_of([
        (40, 40, "Your invoice", 12),
        (40, 100, "| ·", 9),
        (40, 120, "Customer", 9),
        (40, 131, "|", 9),
        (60, 680, "Jane Doe", 9), (60, 690, "17 HARBOR RD", 9), (60, 700, "SPRINGFIELD, IL 62701", 9),
    ])
    h = extract_header(doc, LEX, [])
    assert h["recipient_name"].value in (None, "Jane Doe")
