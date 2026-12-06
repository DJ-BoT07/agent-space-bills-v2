"""A language model as a second, independent extractor.

The model sees the page as numbered lines (with coarse x positions so columns survive)
and must *copy* values with the id of the line they are printed on. It never computes.
Each copied value is then located among the words of the cited line(s); a value that is
not printed there is kept without word ids, so grounding drops it to null downstream.
"""

from __future__ import annotations

import re

from app.adapters.base import LlmProvider, SchemaInvalid
from app.extractors.types import CandidateAmount, CandidateDocument, CandidateLine, CandidateTax, Cited
from app.layout.types import DocLayout, Line, Word
from app.normalise.text import fold

MAX_PROMPT_CHARS = 24_000  # about 6k tokens; longer documents are sent page by page

SYSTEM = """You read utility and telecom bills and copy figures out of them. Answer with JSON only.
Rules:
- Copy every value EXACTLY as printed (same digits, separators, brackets, spelling). Never compute,
  convert, translate or reformat anything.
- For every value give the id of the line it is printed on (like "p1l12"). If a value is not printed,
  use null. Do not guess.
- line_items are charge or credit lines only. Rows such as "carried forward", "brought forward",
  "subtotal" or "current charges" are NOT line items.
- taxes are taxes or levies printed OUTSIDE the charge lines (in the summary).
- other_amounts are money amounts outside the charge lines that are not the previous balance,
  payments, taxes or the amount due (for example an item billed in another currency). Projections,
  estimates and usage figures are not amounts.
"""

# What each header field is, in words a model reads on any bill (no provider names).
FIELD_HINTS = {
    "document_number": "the bill / invoice / statement number",
    "document_date": "the date the bill was issued (bill date, issue date, statement date)",
    "issuer_name": "the name of the company that issued the bill (the utility or provider)",
    "issuer_id": "the issuer's tax or registration id (GSTIN, VAT no., ABN, ...), not a phone number",
    "recipient_name": "the customer's name: the person or company being billed (often under 'Customer', "
                      "'Bill to', 'Name' or above the customer's address)",
    "recipient_id": "the customer's account / consumer / customer number",
    "currency": "the currency the amounts are in (a code or symbol as printed)",
    "billing_period_start": "the first day of the billing period",
    "billing_period_end": "the last day of the billing period",
    "due_date": "the date payment is due",
}


def focus_text(missing: list[str]) -> str:
    """The part of the prompt that points the model at what the rules could not find."""
    if not missing:
        return ""
    rows = "\n".join(f"- {k}: {FIELD_HINTS.get(k, k)}" for k in missing)
    return ("\n\nA rule-based reader could not find these header fields. Look for each one carefully:\n"
            f"{rows}\n"
            "For each: copy the value exactly as printed and give the id of the line it is printed on. "
            "If it is not printed on the bill, use null. Never guess, translate, abbreviate or join text "
            "from different places; a label alone (like 'Customer') is not a value.\n"
            "Still answer with the COMPLETE JSON object described above (header, line_items, amount_due, "
            "and the rest); these fields go inside \"header\" like the others.")


HEADER_FIELDS = tuple(FIELD_HINTS)

_V = {"type": ["string", "null"]}
_CITED = {"type": "object", "properties": {"value": _V, "line": _V}, "required": ["value", "line"]}
SCHEMA = {
    "type": "object",
    "properties": {
        "header": {
            "type": "object",
            "properties": {k: _CITED for k in (
                "document_number", "document_date", "issuer_name", "issuer_id", "recipient_name",
                "recipient_id", "currency", "billing_period_start", "billing_period_end", "due_date")},
        },
        "line_items": {"type": "array", "items": {"type": "object", "properties": {
            "line": _V, "description": _V, "code": _V, "quantity": _V, "unit": _V, "rate": _V, "amount": _V},
            "required": ["line", "description", "amount"]}},
        "previous_balance": _CITED,
        "payments": _CITED,
        "taxes": {"type": "array", "items": {"type": "object", "properties": {
            "line": _V, "label": _V, "rate": _V, "amount": _V}, "required": ["line", "amount"]}},
        "amount_due": _CITED,
        "other_amounts": {"type": "array", "items": {"type": "object", "properties": {
            "line": _V, "label": _V, "amount": _V, "currency": _V,
            "part_of_amount_due": {"type": ["boolean", "null"]}}, "required": ["line", "amount"]}},
    },
    "required": ["header", "line_items", "amount_due"],
}


def render_lines(lines: list[Line], page_width: float) -> str:
    """'p1l12 [x.05] Grundpreis / Base fee [x.58] GP-S [x.70] 3 Monat ...'"""
    out = []
    for ln in lines:
        parts, prev = [], None
        for w in ln.words:
            if prev is None or w.x0 - prev.x1 > 0.02 * page_width:
                parts.append(f"[x{w.x0 / page_width:.2f}]")
            parts.append(w.text)
            prev = w
        out.append(f"{ln.id} " + " ".join(parts))
    return "\n".join(out)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", fold(s)).strip().strip(".,;:")


class LlmExtractor:
    def __init__(self, provider: LlmProvider, timeout_s: float = 120.0):
        self.provider = provider
        self.name = f"llm:{provider.name}"
        self.timeout_s = timeout_s

    # -- grounding helpers -------------------------------------------------------------
    def _lines(self, doc: DocLayout) -> dict[str, Line]:
        return {ln.id: ln for ln in doc.all_lines()}

    def _cite(self, value, line_id, lines: dict[str, Line], wrap: bool = False) -> Cited:
        if value is None or str(value).strip() == "":
            return Cited()
        value = str(value).strip()
        ids = [line_id] if line_id in lines else []
        if wrap and ids:  # a wrapped description may continue on the next line
            nxt = f"{line_id[:line_id.index('l') + 1]}{int(line_id[line_id.index('l') + 1:]) + 1}"
            if nxt in lines:
                ids.append(nxt)
        words: list[Word] = [w for i in ids for w in lines[i].words]
        target = _norm(value)
        for a in range(len(words)):  # the shortest contiguous run of words whose text equals the value
            for b in range(a + 1, min(len(words), a + 40) + 1):
                text = _norm(" ".join(w.text for w in words[a:b]))
                if text == target:
                    return Cited(value, [w.id for w in words[a:b]])
                if len(text) > len(target) + 2:
                    break
        return Cited(value, [])  # not printed where the model said: grounding will drop it

    # -- extraction --------------------------------------------------------------------
    def _ask(self, doc: DocLayout, lines: list[Line], missing: list[str] | None = None) -> dict:
        width = doc.pages[0].width
        user = "Bill text, one printed line per row (id, then words; [x..] marks a column position):\n\n"
        user += render_lines(lines, width)
        user += focus_text(missing or [])
        data = self.provider.extract_json(SYSTEM, user, SCHEMA, self.timeout_s)
        # Hosted structured output is not always enforced: a model sometimes answers with only
        # some sections. What it did answer is still usable (every value is grounded against the
        # page later); a missing section means "the model said nothing", never a value.
        if isinstance(data, dict):
            # header fields answered at the top level ({"due_date": {...}}): they are header fields
            stray = {k: data.pop(k) for k in list(data) if k in HEADER_FIELDS and k not in SCHEMA["properties"]}
            if stray:
                header = data.get("header") if isinstance(data.get("header"), dict) else {}
                data["header"] = {**stray, **header}
        if not isinstance(data, dict) or not any(k in data for k in SCHEMA["properties"]):
            raise SchemaInvalid("no bill fields in the answer")
        for key in SCHEMA["properties"]:
            if key not in data:
                self.missing_sections.add(key)
        return data

    def extract(self, doc: DocLayout, missing: list[str] | None = None) -> CandidateDocument:
        """missing: header fields the rules could not find; the prompt points the model at them."""
        self.missing_sections: set[str] = set()
        all_lines = doc.all_lines()
        text = render_lines(all_lines, doc.pages[0].width)
        if len(text) <= MAX_PROMPT_CHARS:
            parts = [self._ask(doc, all_lines, missing)]
        else:
            parts = [self._ask(doc, p.lines, missing) for p in doc.pages if p.lines]
        try:
            out = self._to_candidate(doc, parts)
            if self.missing_sections:
                out.notes.append("model_answer_incomplete:" + ",".join(sorted(self.missing_sections)))
            return out
        except (AttributeError, TypeError, ValueError, KeyError) as exc:
            # wrong JSON types (e.g. a json_object reply without the schema): rotate, don't crash
            raise SchemaInvalid(f"unexpected structure: {type(exc).__name__}: {exc}") from None

    def _to_candidate(self, doc: DocLayout, parts: list[dict]) -> CandidateDocument:
        lines = self._lines(doc)
        out = CandidateDocument(extractor=self.name, layout_kind="llm")
        for part in parts:  # page by page: first non-null header value wins, lines concatenate
            for key, cited in (part.get("header") or {}).items():
                if key not in out.header or not out.header[key].word_ids:  # a grounded value beats an ungrounded one
                    out.header[key] = self._cite((cited or {}).get("value"), (cited or {}).get("line"), lines)
            for li in part.get("line_items") or []:
                lid = li.get("line")
                m = re.fullmatch(r"p(\d+)l\d+", lid) if isinstance(lid, str) else None
                out.lines.append(CandidateLine(
                    page=int(m.group(1)) if m else 1,
                    description=self._cite(li.get("description"), lid, lines, wrap=True),
                    code=self._cite(li.get("code"), lid, lines),
                    quantity=self._cite(li.get("quantity"), lid, lines),
                    uom=self._cite(li.get("unit"), lid, lines),
                    rate=self._cite(li.get("rate"), lid, lines),
                    total=self._cite(li.get("amount"), lid, lines),
                ))
            for kind, key in (("previous_balance", "previous_balance"), ("payment", "payments")):
                c = part.get(key) or {}
                if c.get("value"):
                    out.amounts.append(CandidateAmount(kind=kind, label=Cited(), amount=self._cite(c.get("value"), c.get("line"), lines)))
            for t in part.get("taxes") or []:
                out.taxes.append(CandidateTax(label=Cited(t.get("label")), amount=self._cite(t.get("amount"), t.get("line"), lines),
                                              rate=self._cite(t.get("rate"), t.get("line"), lines)))
            due = part.get("amount_due") or {}
            if due.get("value") and not out.declared_total.word_ids:
                out.declared_total = self._cite(due.get("value"), due.get("line"), lines)
            for o in part.get("other_amounts") or []:
                out.amounts.append(CandidateAmount(
                    kind="other_billed", label=Cited(o.get("label")), amount=self._cite(o.get("amount"), o.get("line"), lines),
                    currency=self._cite(o.get("currency"), o.get("line"), lines),
                    in_amount_due=o.get("part_of_amount_due") if isinstance(o.get("part_of_amount_due"), bool) else None))
        for a in out.amounts:
            a.after_line = len(out.lines)
        return out
