"""The model on request fills header text the rules left null, under the brief's rules:
only what is printed (on the line it cites), null over a guess, and never trusted silently."""

from decimal import Decimal

from app.adapters.router import ProviderRouter
from app.pipeline.extract import extract_candidates, verify
from tests.test_header_rules import page_of


class Recording:
    name = "groq"

    def __init__(self, answer):
        self.answer, self.prompts = answer, []

    def health(self):
        return True

    def extract_json(self, system, user, schema, timeout_s):
        self.prompts.append(user)
        return self.answer(user) if callable(self.answer) else self.answer


def bill():
    # a name printed under a bare 'Customer' label, beside another column: no rule names it
    return page_of([
        (40, 40, "WESTRIDGE ELECTRICITY", 16),
        (40, 186, "Customer", 8), (380, 186, "Service address", 8),
        (40, 198, "Aarav Mehta", 8), (380, 198, "Flat 8B, Maple Residency", 8),
        (40, 300, "Amount due INR 1,453.99", 9),
    ])


def line_of(doc, text):
    return next(ln.id for ln in doc.all_lines() if text in ln.text)


def answer_with(name, line):
    return lambda user: {"header": {"recipient_name": {"value": name, "line": line}},
                         "line_items": [], "amount_due": {"value": None, "line": None}}


def test_the_model_is_told_which_header_fields_are_missing():
    doc = bill()
    p = Recording({"header": {}, "line_items": [], "amount_due": {"value": None, "line": None}})
    ex = extract_candidates(doc, ProviderRouter([p]), on_request=True)
    prompt = p.prompts[0]
    assert "could not find these header fields" in prompt
    assert "- recipient_name: the customer's name" in prompt
    for key in ("issuer_name",):  # found by the rules: not asked about specially
        if ex.candidate.header.get(key):
            assert f"- {key}:" not in prompt


def test_a_printed_name_only_the_model_found_is_used_but_flagged():
    doc = bill()
    p = Recording(answer_with("Aarav Mehta", line_of(doc, "Aarav")))
    ex = extract_candidates(doc, ProviderRouter([p]), on_request=True)
    result, fields = verify(doc, ex, "t.pdf", Decimal("0.80"))
    assert result.header.recipient_name == "Aarav Mehta"
    assert fields["header.recipient_name"].confidence < Decimal("0.80")  # a person confirms it
    assert "from_model:header.recipient_name" in result.review_reasons
    assert "header.recipient_name" in result.model_check["filled_by_model"]


def test_a_name_not_printed_on_the_cited_line_stays_null():
    doc = bill()
    for name, line in (("Aarav K. Mehta", line_of(doc, "Aarav")),       # not as printed
                       ("Aarav Mehta", line_of(doc, "WESTRIDGE")),       # not on that line
                       ("Customer", line_of(doc, "Customer"))):          # a label is not a name
        p = Recording(answer_with(name, line))
        ex = extract_candidates(doc, ProviderRouter([p]), on_request=True)
        result, _ = verify(doc, ex, "t.pdf", Decimal("0.80"))
        assert result.header.recipient_name in (None, "Customer") and result.header.recipient_name != "Aarav K. Mehta"
        if result.header.recipient_name == "Customer":
            raise AssertionError("a bare label was accepted as the customer's name")
