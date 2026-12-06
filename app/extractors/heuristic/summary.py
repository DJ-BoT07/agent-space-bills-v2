"""Summary amounts outside the charge lines: balance, payments, taxes, amount due, and
anything else billed (or explicitly not billed) this cycle."""

from __future__ import annotations

import re

from app.extractors.heuristic.lexicon import Lexicon, TextRun
from app.extractors.types import CandidateAmount, CandidateDocument, CandidateTax, Cited
from app.layout.types import Line, Word
from app.normalise.currency import currency_from_text, iso_codes_in
from app.normalise.dates import find_dates
from app.normalise.numbers import PERCENT_RE, Locale, parse_number
from app.normalise.text import fold

KIND_ORDER = ("tax_total", "declared_total", "previous_balance", "payment", "balance_forward", "subtotal_running",
              "subtotal", "tax")


def _money_words(words: list[Word], locale: Locale) -> list[Word]:
    out = []
    for w in words:
        if "%" in w.text:
            continue
        p = parse_number(w.text, locale)
        if p is not None and p.decimals == 2 or (p is not None and w.text.startswith("(") and p.decimals >= 1):
            out.append(w)
    return out


def _kind(run: TextRun, lex: Lexicon) -> str | None:
    for kind in KIND_ORDER:
        if run.search(lex.patterns("amounts", kind)):
            return kind
    return None


def _currency_cite(words: list[Word]) -> Cited:
    for w in words:
        codes = iso_codes_in(w.text)
        if codes:
            return Cited(codes[0], [w.id])
    for w in words:
        if currency_from_text(w.text):
            return Cited(w.text.strip("():"), [w.id])
    return Cited()


def extract_summary(lines: list[Line], doc: CandidateDocument, lex: Lexicon, locale: Locale, n_lines: int) -> None:
    """Fill doc.amounts / doc.taxes / doc.declared_total from summary lines (in place)."""
    not_due = lex.patterns("not_in_amount_due")
    projection = lex.patterns("projection")
    base = currency_from_text(doc.header["currency"].value) if doc.header.get("currency") else None
    if base is None and doc.currency_inferred:
        base = doc.currency_inferred[0]
    for idx, line in enumerate(lines):
        run = TextRun(line.words)
        if run.search(projection):
            continue  # projections and usage summaries are not amounts billed
        if not _money_words(line.words, locale):
            # A labelled amount whose figure can't be read ('PAYMENTS RECEIVED (400.001') must
            # not vanish (it would count as 0): cite the figure so it becomes 'unreadable'.
            kind = _kind(run, lex)
            # an attempted amount: digits and separators only, with a decimal mark (not an id like DE301477219)
            digits = [w for w in line.words if re.fullmatch(r"[\d.,()\-]*\d[.,]\d[\d.,()\-]*", w.text)
                      and not find_dates(w.text)]
            if kind in ("previous_balance", "payment", "balance_forward", "declared_total", "tax", "tax_total",
                        "subtotal") and digits:
                tail = digits[-1]
                if tail.x0 > line.words[0].x1:
                    label_words = [w for w in line.words if w.x1 <= tail.x0 + 0.5 and w is not tail]
                    _classify(doc, lex, label_words, tail, line, base, False, n_lines)
            continue
        if run.search(projection):
            continue  # projections and usage summaries are not amounts billed
        nxt_line = lines[idx + 1] if idx + 1 < len(lines) else None
        close = nxt_line is not None and nxt_line.top - line.bottom < 2 * max(line.bottom - line.top, 1)
        nxt = TextRun(nxt_line.words) if close else None
        excluded_line = bool(run.search(not_due) or (nxt and nxt.search(not_due)))
        for label_words, amount in _pairs(line.words, locale):
            _classify(doc, lex, label_words, amount, line, base, excluded_line, n_lines)


def _pairs(words: list[Word], locale: Locale) -> list[tuple[list[Word], Word]]:
    """Split a line into (label words, amount) pairs: 'Total taxes 19.00  Amount due 119.00'
    is two pairs. Words after the last amount (e.g. 'invoiced separately.') are dropped."""
    money = set(id(w) for w in _money_words(words, locale))
    pairs, label = [], []
    for w in words:
        if id(w) in money:
            pairs.append((label, w))
            label = []
        else:
            label.append(w)
    return pairs


def _classify(doc: CandidateDocument, lex: Lexicon, label_words: list[Word], amount: Word, line: Line,
              base: str | None, excluded_line: bool, n_lines: int) -> None:
    label = Cited.of(label_words)
    currency = _currency_cite(label_words + [amount]) or _currency_cite(line.words)
    dollar_base = base in ("USD", "CAD", "AUD", "NZD", "SGD", "HKD")  # '$' then means the base currency
    if not currency and not dollar_base and any("$" in w.text for w in label_words + [amount]):
        doc.notes.append(f"ambiguous_currency:'$' on {fold(label.value or '')[:40]}")
    kind = _kind(TextRun(label_words), lex)
    code = currency_from_text(currency.value) if currency else None
    foreign = code is not None and base is not None and code != base
    excluded = excluded_line and kind not in ("declared_total", "subtotal", "subtotal_running", "tax_total")

    if foreign or excluded:
        doc.amounts.append(CandidateAmount(
            kind="other_billed", label=label, amount=Cited(amount.text, [amount.id]),
            currency=currency, in_amount_due=False if excluded else None, after_line=n_lines))
        return
    if kind == "declared_total":
        doc.declared_total = Cited(amount.text, [amount.id])  # the last one printed wins
        doc.declared_totals_seen.append(Cited(amount.text, [amount.id]))  # all must agree
        if currency.value and not doc.header.get("currency"):
            doc.header["currency_from_total"] = currency
    elif kind == "tax_total":
        doc.tax_total_printed = Cited(amount.text, [amount.id])
    elif kind == "tax":
        rate_word = next((w for w in label_words if PERCENT_RE.search(w.text)), None)
        doc.taxes.append(CandidateTax(
            label=label, amount=Cited(amount.text, [amount.id]),
            rate=Cited(rate_word.text, [rate_word.id]) if rate_word else Cited()))
    elif kind in ("previous_balance", "payment", "balance_forward", "subtotal", "subtotal_running"):
        doc.amounts.append(CandidateAmount(
            kind=kind, label=label, amount=Cited(amount.text, [amount.id]),
            currency=currency, after_line=n_lines))
    else:
        doc.notes.append(f"unclassified_amount:{fold(label.value or '')[:40]}={amount.text}")
