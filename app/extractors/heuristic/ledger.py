"""Ledger layouts: no table header and no cards; each charge is one printed row that states
its own arithmetic, `<description> <qty> <unit> x|@|at <rate> [=] <amount>`, mixed with plain
`<description> <amount>` rows, subtotals and taxes.

Generic rules, no provider names:
  - A page qualifies only if it has at least one priced row (qty, unit, connector, rate).
    The priced rows' amounts are right-aligned; that column's right edge bounds the main
    column, so a sidebar to its right ('· $26.52 transmission charges') is never read.
  - Lines of the main column are split into regions at large vertical gaps. A region with a
    priced row is a charges region; it is read top-down as sections:
      rows ... subtotal [taxes] [section total]
    A row printed before the section's subtotal is a line item whatever it is called (the
    brief: anything printed as a charge line stays a line). A tax after the subtotal is a
    tax outside the lines. Subtotals and section totals become checkpoints over that section.
  - A line with no amount directly under a row, at the row's indent and with no indented
    rows under it, continues that row's description ('Clean Power -Off-Peak' / 'Summer').
    An outdented line followed by indented rows is a heading and is not part of any row.
  - A section whose priced rows all repeat in another section is a summary of it (a usage
    chart that restates the charges) and is dropped, so nothing is counted twice.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from statistics import median

from app.extractors.heuristic.lexicon import Lexicon, TextRun
from app.extractors.heuristic.table import is_summary_label
from app.extractors.types import CandidateAmount, CandidateLine, CandidateTax, Cited
from app.layout.lines import median_height
from app.layout.types import Line, PageLayout, Word
from app.normalise.numbers import PERCENT_RE, Locale, looks_numeric, parse_number
from app.normalise.text import fold
from app.normalise.units import is_unit_token

LEFT_TO_SUMMARY = ("previous_balance", "payment", "balance_forward", "declared_total", "tax_total")
FILLER = {"=", "-", "–", "\xad", ":", "·", "|"}


@dataclass
class Section:
    page: int
    rows: list[CandidateLine] = field(default_factory=list)
    priced: list[tuple[Decimal | None, Decimal | None, Decimal | None]] = field(default_factory=list)
    checkpoints: list[CandidateAmount] = field(default_factory=list)  # after_line/from_line relative
    taxes: list[CandidateTax] = field(default_factory=list)
    tax_after: list[int] = field(default_factory=list)
    consumed: set[str] = field(default_factory=set)


def _money(w: Word, locale: Locale) -> bool:
    if "%" in w.text:
        return False
    p = parse_number(w.text, locale)
    return p is not None and p.decimals >= 1


def _value(text: str | None, locale: Locale) -> Decimal | None:
    p = parse_number(text, locale) if text else None
    return p.value if p else None


def _priced(words: list[Word], connectors: set[str], locale: Locale) -> tuple[int, int, int, int] | None:
    """(qty, unit, rate, amount) word indexes of `<qty> <unit> <connector> <rate> [=] <amount>`."""
    for i in range(1, len(words) - 2):
        if not (is_unit_token(words[i].text, strict=False) and looks_numeric(words[i - 1].text)):
            continue
        if fold(words[i + 1].text) not in connectors or not looks_numeric(words[i + 2].text):
            continue
        for j in range(i + 3, len(words)):
            if _money(words[j], locale):
                return i - 1, i, i + 2, j
            if words[j].text not in FILLER:
                break
    return None


def _description(words: list[Word]) -> list[Word]:
    out = [w for w in words if w.text not in FILLER and w.text.strip("\xad")]
    while out and not any(ch.isalnum() for ch in out[-1].text):
        out.pop()
    return out


def _regions(lines: list[Line], h: float) -> list[list[Line]]:
    out: list[list[Line]] = []
    for ln in sorted(lines, key=lambda x: x.top):
        if out and ln.top - out[-1][-1].bottom <= 2.5 * h:
            out[-1].append(ln)
        else:
            out.append([ln])
    return out


def _page_sections(page: PageLayout, lex: Lexicon, locale: Locale, connectors: set[str]) -> list[Section]:
    found = [(ln, _priced(ln.words, connectors, locale)) for ln in page.lines]
    amounts = [ln.words[p[3]] for ln, p in found if p]
    if not amounts:
        return []
    col_x1 = median(w.x1 for w in amounts)
    tol = 0.015 * page.width
    h = median_height(page.words)

    def main(ln: Line) -> list[Word]:
        return [w for w in ln.words if w.x0 <= col_x1 + 2]

    main_lines = [Line(id=ln.id, page=ln.page, words=main(ln)) for ln in page.lines if main(ln)]
    sections: list[Section] = []
    for region in _regions(main_lines, h):
        if not any(_priced(ln.words, connectors, locale) for ln in region):
            continue
        sec = Section(page.page)
        after_subtotal = False
        last_row: tuple[CandidateLine, Line] | None = None
        for k, ln in enumerate(region):
            ws = ln.words
            p = _priced(ws, connectors, locale)
            col_amount = next((w for w in reversed(ws) if _money(w, locale) and abs(w.x1 - col_x1) <= tol), None)
            if p:
                if after_subtotal:  # rows after a closed section start a new one
                    sections.append(sec)
                    sec, after_subtotal = Section(page.page), False
                q, u, r, a = p
                row = CandidateLine(
                    page=page.page, description=Cited.of(_description(ws[:q])),
                    quantity=Cited.of([ws[q]]), uom=Cited.of([ws[u]]), rate=Cited.of([ws[r]]),
                    total=Cited(ws[a].text, [ws[a].id]))
                sec.rows.append(row)
                sec.priced.append((_value(ws[q].text, locale), _value(ws[r].text, locale), _value(ws[a].text, locale)))
                sec.consumed.add(ln.id)
                last_row = (row, ln)
                continue
            if col_amount is not None:
                label = [w for w in ws if w.x1 <= col_amount.x0 + 0.5]
                kind = is_summary_label(Line(id=ln.id, page=ln.page, words=label), lex)
                if kind in LEFT_TO_SUMMARY or not any(ch.isalpha() for w in label for ch in w.text):
                    last_row = None
                    continue
                if kind in ("subtotal", "subtotal_running"):
                    sec.checkpoints.append(CandidateAmount(
                        kind="subtotal", label=Cited.of(_description(label)),
                        amount=Cited(col_amount.text, [col_amount.id]), after_line=len(sec.rows)))
                    sec.consumed.add(ln.id)
                    if after_subtotal:  # the section's total: the section is closed
                        sections.append(sec)
                        sec, after_subtotal = Section(page.page), False
                    else:
                        after_subtotal = True
                    last_row = None
                    continue
                if after_subtotal:
                    if kind == "tax":
                        rate = next((w for w in label if PERCENT_RE.search(w.text)), None)
                        base = [w for w in label if _money(w, locale) and (rate is None or w.x1 <= rate.x0)]
                        desc = [w for w in label if w not in base and w is not rate]
                        sec.taxes.append(CandidateTax(
                            label=Cited.of(_description(desc)), amount=Cited(col_amount.text, [col_amount.id]),
                            rate=Cited(rate.text, [rate.id]) if rate else Cited(),
                            base=Cited(base[-1].text, [base[-1].id]) if base else Cited()))
                        sec.tax_after.append(len(sec.rows))
                        sec.consumed.add(ln.id)
                    last_row = None  # anything else after a subtotal is left to the summary pass
                    continue
                row = CandidateLine(page=page.page, description=Cited.of(_description(label)),
                                    total=Cited(col_amount.text, [col_amount.id]))
                sec.rows.append(row)
                sec.consumed.add(ln.id)
                last_row = (row, ln)
                continue
            # no amount: a wrapped description, or a heading
            if last_row is not None and not any(_money(w, locale) for w in ws):
                row, row_line = last_row
                nxt = region[k + 1] if k + 1 < len(region) else None
                desc_x0 = doc_x0(row, row_line)
                indented_below = nxt is not None and nxt.words[0].x0 > ws[0].x0 + 0.01 * page.width
                if (ln.top - row_line.bottom < 0.6 * h and abs(ws[0].x0 - desc_x0) < 0.01 * page.width
                        and not indented_below):
                    extra = _description(ws)
                    row.description = Cited(f"{row.description.value or ''} {' '.join(w.text for w in extra)}".strip(),
                                            row.description.word_ids + [w.id for w in extra])
                    sec.consumed.add(ln.id)
                    last_row = (row, ln)
                    continue
            last_row = None
        sections.append(sec)
    return [s for s in sections if s.rows or s.checkpoints or s.taxes]


def doc_x0(row: CandidateLine, line: Line) -> float:
    first = row.description.word_ids[0] if row.description.word_ids else None
    return next((w.x0 for w in line.words if w.id == first), line.words[0].x0)


def _is_summary_of_another(sec: Section, sections: list[Section]) -> bool:
    keys = [k for k in sec.priced if None not in k]
    if not keys:
        return False
    for other in sections:
        if other is sec or len(other.rows) < len(sec.rows):
            continue
        if all(k in other.priced for k in keys) and (len(other.rows) > len(sec.rows) or sections.index(other) > sections.index(sec)):
            return True
    return False


def extract_ledger(pages: list[PageLayout], lex: Lexicon, locale: Locale) -> tuple[
        list[CandidateLine], list[CandidateAmount], list[CandidateTax], set[str], list[str]]:
    """Returns (lines, checkpoints, taxes, consumed line ids, notes)."""
    connectors = {fold(str(c)) for c in lex.raw["card_connectors"]}
    sections = [s for p in pages for s in _page_sections(p, lex, locale, connectors)]
    notes: list[str] = []
    kept = []
    for s in sections:
        if _is_summary_of_another(s, sections):
            notes.append(f"ledger_section_repeats_another:page{s.page}")
        else:
            kept.append(s)
    rows: list[CandidateLine] = []
    checkpoints: list[CandidateAmount] = []
    taxes: list[CandidateTax] = []
    consumed: set[str] = set()
    for s in kept:
        offset = len(rows)
        rows.extend(s.rows)
        for cp in s.checkpoints:
            cp.from_line = offset
            cp.after_line += offset
            checkpoints.append(cp)
        for t, after in zip(s.taxes, s.tax_after):
            t.after_line = offset + after
            t.from_line = offset
            taxes.append(t)
        consumed |= s.consumed
    return rows, checkpoints, taxes, consumed, notes
