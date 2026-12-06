"""Merge the heuristic and the LLM proposals field by field.

- Both grounded, both readable and equal (after normalisation): *agreement*, which counts
  as corroboration (text-layer fields only: on a scan both read the same OCR words).
- Only one grounded: that one is used (so a model can fill what the rules missed).
- Both grounded and different: the heuristic value is kept (label-anchored, deterministic)
  and the field is marked *disagreement*: corroboration 0.5 and a review reason.
- Line items: the heuristic lines are kept when it found any; the model's are used only when
  the rules found none. Lines are aligned by description (token overlap, in order), never by
  position alone, and only aligned pairs are compared.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.extractors.heuristic.header import name_rejection
from app.extractors.heuristic.lexicon import load_lexicon
from app.extractors.types import CandidateDocument, CandidateLine, Cited
from app.layout.types import DocLayout
from app.normalise.currency import currency_from_text
from app.normalise.dates import find_dates
from app.normalise.numbers import detect_locale, parse_number
from app.normalise.text import fold
from app.verify.grounding import ground

DATE_KEYS = {"document_date", "billing_period_start", "billing_period_end", "due_date"}
HEADER_FIELD = {"currency": "base_unit"}  # candidate key -> brief column
NAME_KEYS = {"issuer_name", "recipient_name"}


@dataclass
class MergeResult:
    candidate: CandidateDocument
    agreements: set[str] = field(default_factory=set)
    disagreements: set[str] = field(default_factory=set)
    notes: list[str] = field(default_factory=list)


def _tokens(c: Cited) -> set[str]:
    return {t for t in fold(c.value or "").replace("/", " ").split() if len(t) > 1}


def align(h: list[CandidateLine], m: list[CandidateLine]) -> list[tuple[int, int]]:
    """Monotonic alignment by description token overlap (Jaccard >= 0.5)."""
    pairs, j = [], 0
    for i, hl in enumerate(h):
        ht = _tokens(hl.description)
        for k in range(j, len(m)):
            mt = _tokens(m[k].description)
            if ht and mt and len(ht & mt) / len(ht | mt) >= 0.5:
                pairs.append((i, k))
                j = k + 1
                break
    return pairs


def merge(doc: DocLayout, h: CandidateDocument, m: CandidateDocument) -> MergeResult:
    locale, decided = detect_locale([w.text for w in doc.all_words()])

    def ok(c: Cited) -> bool:
        return bool(c) and ground(c, doc, allow_part=True)[1] > 0

    def num(c: Cited):
        p = parse_number(c.value, locale, decided) if c else None
        return p.value if p else None

    def norm(key: str, c: Cited):
        if key in DATE_KEYS:
            d = find_dates(c.value)
            return d[0].value if d else None
        if key == "currency":
            return currency_from_text(c.value)
        text = " ".join(fold(c.value).split()).strip(".,;:")
        return text or None

    res = MergeResult(candidate=h)
    out = h

    def compare(col: str, a, b, a_text: str | None, b_text: str | None) -> None:
        if a is None or b is None:
            res.notes.append(f"unreadable_in_one_extractor:{col}")  # None == None is not agreement
            return
        if a == b:
            res.agreements.add(col)
        else:
            res.disagreements.add(col)
            res.notes.append(f"extractor_disagreement:{col}: rules '{a_text}' vs model '{b_text}'")

    lex = load_lexicon()

    # header fields
    for key in sorted(set(h.header) | set(m.header)):
        hc, mc = h.header.get(key) or Cited(), m.header.get(key) or Cited()
        if key in NAME_KEYS and mc.word_ids and name_rejection(doc.words(mc.word_ids), lex):
            mc = Cited()  # the model's 'name' is a label, a page label, an amount or a date: the rules' checks apply
        col = f"header.{HEADER_FIELD.get(key, key)}"
        if ok(hc) and ok(mc):
            compare(col, norm(key, hc), norm(key, mc), hc.value, mc.value)
        elif ok(mc) and not ok(hc):
            out.header[key] = mc
            res.notes.append(f"from_model:{col}")

    # amount due
    if ok(h.declared_total) and ok(m.declared_total):
        compare("header.declared_total", num(h.declared_total), num(m.declared_total),
                h.declared_total.value, m.declared_total.value)
    elif ok(m.declared_total) and not ok(h.declared_total):
        out.declared_total = m.declared_total
        res.notes.append("from_model:header.declared_total")

    # previous balance / payments / amounts outside the lines: compare sums of readable values
    def total(values):
        return None if not values or any(v is None for v in values) else sum(values)

    for kind, col in (("previous_balance", "header.adjustment_1"), ("payment", "header.adjustment_2"),
                      ("other_billed", "header.adjustment_3")):
        hv = [num(a.amount) for a in h.amounts if a.kind == kind and ok(a.amount)]
        mv = [num(a.amount) for a in m.amounts if a.kind == kind and ok(a.amount)]
        if hv and mv:
            compare(col, total(hv), total(mv), str(total(hv)), str(total(mv)))
        elif mv and not any(a.kind == kind for a in h.amounts):
            out.amounts.extend(a for a in m.amounts if a.kind == kind and ok(a.amount))
            res.notes.append(f"from_model:{col}")
        elif hv and not mv and kind == "other_billed":
            pass  # the model not mentioning an aside is no evidence either way
    ht = [num(t.amount) for t in h.taxes if ok(t.amount)]
    mt = [num(t.amount) for t in m.taxes if ok(t.amount)]
    if ht and mt:
        compare("header.total_tax_amount", total(ht), total(mt), str(total(ht)), str(total(mt)))
    elif mt and not h.taxes:
        out.taxes = [t for t in m.taxes if ok(t.amount)]
        res.notes.append("from_model:header.total_tax_amount")

    # line items
    m_lines = [ln for ln in m.lines if ok(ln.total)]
    if h.lines:
        pairs = align(h.lines, m_lines)
        for i, k in pairs:
            if ok(h.lines[i].total):
                compare(f"line_items[{i + 1}].line_total", num(h.lines[i].total), num(m_lines[k].total),
                        h.lines[i].total.value, m_lines[k].total.value)
        if m_lines and (len(m_lines) != len(h.lines) or len(pairs) != len(h.lines)):
            res.notes.append(f"extractor_disagreement:line_count: rules {len(h.lines)} vs model {len(m_lines)}, "
                             f"{len(pairs)} aligned by description")
    elif m_lines:
        out.lines = m_lines
        res.notes.append(f"line_items_from_model:{len(m_lines)}")

    out.extractor = f"{h.extractor}+{m.extractor}"
    return res
