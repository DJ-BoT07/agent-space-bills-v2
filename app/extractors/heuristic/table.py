"""Charge tables: a header row of column labels, then one row per printed amount.

Columns are located from the header labels. Cells are assigned by what the token *is*
(a unit word, the numbers either side of it, the amount at the right) with the header
positions as tie-breakers, because long descriptions often run under the next header.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.extractors.heuristic.lexicon import Lexicon, TextRun
from app.extractors.types import CandidateAmount, CandidateLine, Cited
from app.layout.lines import median_height
from app.layout.types import Line, PageLayout, Word
from app.normalise.numbers import Locale, looks_numeric, parse_number
from app.normalise.units import is_unit_token

CODE_RE = re.compile(r"^(?=.*[A-Z0-9])[A-Za-z0-9][A-Za-z0-9\-_/.]*$")
COLS = ("number", "description", "code", "quantity", "unit", "rate", "amount")


@dataclass
class Column:
    name: str
    x0: float
    x1: float

    @property
    def xc(self) -> float:
        return (self.x0 + self.x1) / 2


@dataclass
class TableHeader:
    line: Line
    columns: dict[str, Column]


def detect_header(line: Line, lex: Lexicon) -> TableHeader | None:
    run = TextRun(line.words)
    spans: list[tuple[int, int, str]] = []
    for col in COLS:
        for m in run.search(lex.patterns("columns", col)):
            spans.append((m.start(), m.end(), col))
    # longest match wins an overlap ("rate code" beats "rate")
    spans.sort(key=lambda s: -(s[1] - s[0]))
    taken: list[tuple[int, int, str]] = []
    for s in spans:
        if all(s[1] <= t[0] or s[0] >= t[1] for t in taken):
            taken.append(s)
    cols: dict[str, Column] = {}
    for start, end, name in taken:
        ws = [w for w, off in zip(run.words, run.starts) if start <= off < end]
        if not ws:
            continue
        x0, x1 = min(w.x0 for w in ws), max(w.x1 for w in ws)
        if name in cols:  # bilingual header: "Beschreibung / Description"
            c = cols[name]
            cols[name] = Column(name, min(c.x0, x0), max(c.x1, x1))
        else:
            cols[name] = Column(name, x0, x1)
    # header words no label matched (OCR can garble 'CODE' into 'cone') still mark a column
    labelled = {id(w) for start, end, _ in taken for w, off in zip(run.words, run.starts) if start <= off < end}
    for k, w in enumerate(x for x in line.words if id(x) not in labelled and len(x.text) > 1):
        if not any(c.x0 - 2 <= w.xc <= c.x1 + 2 for c in cols.values()):
            cols[f"unlabelled_{k}"] = Column(f"unlabelled_{k}", w.x0, w.x1)
    # widen amount over a trailing "(Rs.)" / "EUR" printed after the label
    if "amount" in cols:
        tail = [w for w in line.words if w.x0 > cols["amount"].x1 - 1]
        if tail:
            cols["amount"] = Column("amount", cols["amount"].x0, max(w.x1 for w in tail))
    named = {n for n in cols if not n.startswith("unlabelled")}
    if "amount" not in cols or len(named - {"number"}) < 3:
        return None
    _type_unlabelled(cols)
    return TableHeader(line, cols)


def _type_unlabelled(cols: dict[str, "Column"]) -> None:
    """Give an unlabelled column a role by position: the first one right of the
    description is the code column if none was labelled; one just left of the unit
    column is quantity if none was labelled. Rows are still checked token by token."""
    desc = cols.get("description")
    unl = sorted((c for n, c in cols.items() if n.startswith("unlabelled")), key=lambda c: c.x0)
    if desc is None or not unl:
        return
    right = [c for c in unl if c.x0 > desc.x1]
    unit = cols.get("unit")
    if "quantity" not in cols and unit is not None:
        left_of_unit = [c for c in right if c.x1 <= unit.x0 + 2]
        if left_of_unit:
            c = left_of_unit[-1]
            cols["quantity"] = Column("quantity", c.x0, c.x1)
            del cols[c.name]
            right.remove(c)
    if "code" not in cols and right:
        c = right.pop(0)
        cols["code"] = Column("code", c.x0, c.x1)
        del cols[c.name]
    for name in [n for n in cols if n.startswith("unlabelled")]:
        del cols[name]  # untyped header words must not shape the description column


def _money_like(word: Word, locale: Locale) -> bool:
    p = parse_number(word.text, locale)
    return p is not None and p.decimals >= 1


@dataclass
class RowResult:
    line: CandidateLine | None = None
    checkpoint: CandidateAmount | None = None


class TableParser:
    def __init__(self, header: TableHeader, page: PageLayout, lex: Lexicon, locale: Locale):
        self.h = header
        self.cols = header.columns
        self.page = page
        self.lex = lex
        self.locale = locale
        c = self.cols
        amt = c["amount"]
        left_of_amount = c.get("rate") or c.get("unit") or c.get("quantity")
        self.amount_from = (left_of_amount.xc + amt.xc) / 2 if left_of_amount else amt.x0 - 0.05 * page.width
        desc = c.get("description")
        right_of_desc = [col for n, col in c.items() if n not in ("number", "description")
                         and (desc is None or col.x0 > desc.x0)]
        nxt_col = min(right_of_desc, key=lambda col: col.x0, default=amt)
        nxt = nxt_col.x0
        if nxt_col.name == "code":  # codes are left-aligned: their header edge is their edge
            self.desc_limit = nxt - 2
        elif desc:
            self.desc_limit = (desc.x1 + nxt) / 2
        else:
            self.desc_limit = nxt - 2
        self.desc_start = desc.x0 if desc else (c["number"].x1 if "number" in c else 0)

    def starts_in_row_area(self, line: Line) -> bool:
        tol = 0.03 * self.page.width
        first = line.words[0]
        num = self.cols.get("number")
        if num and first.x0 <= num.x1 + tol and first.x1 >= num.x0 - tol:
            return True
        return abs(first.x0 - self.desc_start) <= tol  # descriptions are left-aligned

    def amount_word(self, line: Line) -> Word | None:
        cands = [w for w in line.words if w.xc >= self.amount_from and _money_like(w, self.locale)]
        if cands:
            return cands[-1]
        # a numbered row with something printed in the amount column that does not read as
        # money ('150.00)'): cite it anyway; the assembler marks it unreadable, never drops it
        num = self.cols.get("number")
        first = line.words[0]
        numbered = num is not None and re.fullmatch(r"\d{1,3}\.?", first.text) and first.x1 <= num.x1 + 0.03 * self.page.width
        tail = [w for w in line.words if w.xc >= self.amount_from and any(ch.isdigit() for ch in w.text)]
        return tail[-1] if numbered and tail else None

    def parse(self, line: Line) -> tuple[CandidateLine | None, Word | None]:
        """Return (row, amount word) or (None, None) when the line has no amount."""
        amount = self.amount_word(line)
        if amount is None:
            return None, None
        c = self.cols
        words = [w for w in line.words if w is not amount]
        row = CandidateLine(page=line.page, total=Cited(amount.text, [amount.id]))

        # printed row number
        num = c.get("number")
        if num and words and words[0].x1 <= (c["description"].x0 if "description" in c else self.desc_limit) + 2:
            if re.fullmatch(r"\d{1,3}\.?", words[0].text):
                row.printed_number = Cited(words[0].text, [words[0].id])
                words = words[1:]

        # no 'No.' column found (its header may read 'Item'): a bare row number followed by a
        # wide gap is still the printed row number, not part of the description
        if not row.printed_number and len(words) > 1 and re.fullmatch(r"\d{1,3}\.?", words[0].text):
            char_w = (words[1].x1 - words[1].x0) / max(len(words[1].text), 1)
            if words[1].x0 - words[0].x1 > 2.5 * char_w:
                row.printed_number = Cited(words[0].text, [words[0].id])
                words = words[1:]
        desc_words = [w for w in words if w.x0 < self.desc_limit]
        rest = [w for w in words if w.x0 >= self.desc_limit]

        code_col = c.get("code")
        code_words: list[Word] = []
        if code_col:
            right_edge = self._next_center_after("code")
            code_words = [
                w for w in rest
                if w.xc < right_edge and CODE_RE.match(w.text) and not looks_numeric(w.text)
                and not is_unit_token(w.text, strict=False)
            ][:1]
        rest = [w for w in rest if w not in code_words]

        units = [w for w in rest if is_unit_token(w.text, strict=False)]
        unit = min(units, key=lambda w: abs(w.xc - c["unit"].xc)) if units and "unit" in c else (units[0] if units else None)
        nums = [w for w in rest if looks_numeric(w.text)]
        qty = rate = None
        if unit is not None:
            left = [w for w in nums if w.x1 <= unit.x0 + 1]
            right = [w for w in nums if w.x0 >= unit.x1 - 1]
            qty = left[-1] if left else None
            rate = right[0] if right else None
        else:
            for w in nums:
                target = self._nearest(w, ("quantity", "rate"))
                if target == "quantity" and qty is None:
                    qty = w
                elif target == "rate" and rate is None:
                    rate = w
            # a non-numeric token in the unit column is an unknown unit: keep it as printed
            if "unit" in c:
                odd = [w for w in rest if w not in nums and abs(w.xc - c["unit"].xc) < 0.06 * self.page.width
                       and not any(ch.isdigit() or ch == "%" for ch in w.text)]
                unit = odd[0] if odd else None

        while desc_words and not any(ch.isalnum() for ch in desc_words[-1].text):
            desc_words = desc_words[:-1]  # stray marks at the end of a scanned row ('-', '~', '.')
        row.description = Cited.of(desc_words)
        row.code = Cited.of(code_words)
        row.quantity = Cited.of([qty] if qty else [])
        row.uom = Cited.of([unit] if unit else [])
        row.rate = Cited.of([rate] if rate else [])
        return row, amount

    def _next_center_after(self, name: str) -> float:
        order = sorted(self.cols.values(), key=lambda col: col.xc)
        names = [col.name for col in order]
        i = names.index(name)
        if i + 1 < len(order):
            return (order[i].xc + order[i + 1].xc) / 2 + 0.02 * self.page.width
        return self.page.width

    def _nearest(self, w: Word, names: tuple[str, ...]) -> str | None:
        present = [n for n in names if n in self.cols]
        if not present:
            return None
        return min(present, key=lambda n: abs(self.cols[n].xc - w.xc))


def is_summary_label(line: Line, lex: Lexicon) -> str | None:
    """Which amounts-kind label (if any) the line carries."""
    run = TextRun(line.words)
    for kind in lex.raw["amounts"]:
        if run.search(lex.patterns("amounts", kind)):
            return kind
    return None


def _yields_rows(th: TableHeader, page: PageLayout, below: list[Line], lex: Lexicon, locale: Locale) -> bool:
    """A real table header has at least one parsable row under it (prose with three
    column words does not)."""
    parser = TableParser(th, page, lex, locale)
    return any(parser.starts_in_row_area(ln) and parser.parse(ln)[0] is not None for ln in below[:6])


def extract_tables(pages: list[PageLayout], lex: Lexicon, locale: Locale) -> tuple[list[CandidateLine], list[CandidateAmount], set[str], bool]:
    """Rows and running-subtotal checkpoints from every page's table.

    Returns (lines, checkpoints, consumed line ids, found_any_table).
    """
    rows: list[CandidateLine] = []
    checkpoints: list[CandidateAmount] = []
    consumed: set[str] = set()
    found = False
    carried: TableHeader | None = None
    for page in pages:
        header, start = None, -1
        for i, line in enumerate(page.lines):
            th = detect_header(line, lex)
            if th and _yields_rows(th, page, page.lines[i + 1:], lex, locale):
                header, start = th, i
                break
        if header is None and carried is not None:
            header = carried  # a table that continues onto a page without a repeated header
        if header is None:
            continue
        found = True
        carried = header
        if start >= 0:
            consumed.add(header.line.id)
        parser = TableParser(header, page, lex, locale)
        lh = median_height(page.words)
        prev_row: CandidateLine | None = None
        prev_bottom = header.line.bottom
        for line in page.lines[start + 1:]:
            if not parser.starts_in_row_area(line):
                prev_row = None
                continue
            row, amount = parser.parse(line)
            kind = is_summary_label(line, lex)
            priced = row is not None and bool(row.quantity or row.rate or row.printed_number)
            if row is not None and not row.code and not priced and kind in ("subtotal_running", "subtotal"):
                checkpoints.append(CandidateAmount(
                    kind=kind, label=Cited.of([w for w in line.words if w is not amount]),
                    amount=Cited(amount.text, [amount.id]), after_line=len(rows)))
                consumed.add(line.id)
                prev_row, prev_bottom = None, line.bottom
                continue
            if row is not None and not row.code and not priced and kind is not None:
                break  # summary block printed in the row area ends the table
            if row is not None:
                rows.append(row)
                consumed.add(line.id)
                prev_row, prev_bottom = row, line.bottom
                continue
            # no amount: a wrapped description continues the previous row
            gap = line.top - prev_bottom
            if (prev_row is not None and gap < 1.6 * lh and kind is None
                    and all(w.x0 < parser.desc_limit for w in line.words)):
                prev_row.description = Cited(
                    f"{prev_row.description.value or ''} {line.text}".strip(),
                    prev_row.description.word_ids + [w.id for w in line.words],
                )
                consumed.add(line.id)
                prev_bottom = line.bottom
                continue
            if gap > 3 * lh:
                break  # far below the last row: the table is over
    return rows, checkpoints, consumed, found
