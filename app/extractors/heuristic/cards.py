"""Key-value card layouts: no table header; each charge sits in its own box.

A card is a block of lines (split by vertical whitespace, and by a column gutter when
cards sit side by side) holding a title, an optional `Code X`, an optional
`<qty> <unit> at <rate>`, and one labelled amount.
"""

from __future__ import annotations

from statistics import median

from app.extractors.heuristic.lexicon import Lexicon, TextRun
from app.extractors.heuristic.table import is_summary_label
from app.extractors.types import CandidateLine, Cited
from app.layout.lines import find_column_gutter, group_lines, median_height
from app.layout.types import Line, PageLayout, Word
from app.normalise.numbers import Locale, looks_numeric, parse_number
from app.normalise.text import fold
from app.normalise.units import is_unit_token


def split_columns(page: PageLayout) -> list[Line]:
    """Re-group the page's words into lines, splitting side-by-side columns inside the
    gutter band. Returns lines in reading order: band rows top-down, left before right."""
    gutter = find_column_gutter(page.words, page.width)
    if gutter is None:
        return page.lines
    gx, top, bottom = gutter
    inside = [w for w in page.words if top - 1 <= w.yc <= bottom + 1]
    right_words = [w for w in inside if w.xc >= gx]
    if right_words and sum(looks_numeric(w.text) for w in right_words) > 0.6 * len(right_words):
        return page.lines  # labels on the left, their amounts on the right: one column, not two
    # Decide per row: a row whose right side is only amounts is a label and its amount
    # ('Previous Balance ....... $874.60'), even if other rows in the band are two columns.
    keep: set[int] = set()
    for ln in page.lines:
        lw = [w for w in ln.words if w.xc < gx]
        rw = [w for w in ln.words if w.xc >= gx]
        if lw and rw and all(looks_numeric(w.text) for w in rw) and not any(looks_numeric(w.text) for w in lw[-1:]):
            keep.update(id(w) for w in ln.words)
    inside = [w for w in inside if id(w) not in keep]
    outside = [w for w in page.words if w not in inside]
    left = group_lines([w for w in inside if w.xc < gx], page.page, start=1000)
    right = group_lines([w for w in inside if w.xc >= gx], page.page, start=2000)
    full = group_lines(outside, page.page, start=3000)
    return sorted(full + left + right, key=lambda ln: (ln.top, ln.x0))


def blocks(lines: list[Line], page: PageLayout) -> list[list[Line]]:
    """Group lines into blocks: same column (similar x0) and small vertical gaps."""
    if not lines:
        return []
    lh = median_height(page.words)
    out: list[list[Line]] = []
    for ln in sorted(lines, key=lambda l: (l.top, l.x0)):
        home = None
        for blk in out:
            last = blk[-1]
            same_col = abs(blk[0].x0 - ln.x0) < 0.06 * page.width
            if same_col and 0 <= ln.top - last.bottom < 2.2 * lh:
                home = blk
        if home is None:
            out.append([ln])
        else:
            home.append(ln)
    return out


def _parse_rate_phrase(words: list[Word], connectors: set[str]) -> tuple[Word | None, Word | None, Word | None]:
    """Find `<qty> <unit> <connector> <rate>`; returns (qty, unit, rate)."""
    for i, w in enumerate(words):
        if is_unit_token(w.text, strict=False) and i > 0 and looks_numeric(words[i - 1].text):
            qty = words[i - 1]
            rate = None
            if i + 2 < len(words) and fold(words[i + 1].text) in connectors and looks_numeric(words[i + 2].text):
                rate = words[i + 2]
            return qty, w, rate
    return None, None, None


def parse_card(block: list[Line], lex: Lexicon, locale: Locale) -> CandidateLine | None:
    if len(block) < 2:
        return None
    connectors = {fold(str(c)) for c in lex.raw["card_connectors"]}
    amount_labels = lex.patterns("card_amount_labels")
    title = block[0]
    if is_summary_label(title, lex):
        return None
    code = qty = unit = rate = amount = None
    for ln in block[1:]:
        ws = ln.words
        for i, w in enumerate(ws):
            if fold(w.text).rstrip(":") == "code" and i + 1 < len(ws):
                code = ws[i + 1]
        q, u, r = _parse_rate_phrase(ws, connectors)
        if u is not None:
            qty, unit, rate = q, u, r
        if TextRun(ws).search(amount_labels):
            money = [w for w in ws if (p := parse_number(w.text, locale)) is not None and p.decimals >= 1]
            if money:
                amount = money[-1]
    if amount is None:
        return None
    if code is None and unit is None:
        # a card needs more than a title and an amount, or every labelled total would qualify
        if any(is_summary_label(ln, lex) for ln in block):
            return None
    return CandidateLine(
        page=title.page,
        description=Cited.of(title.words),
        code=Cited.of([code] if code else []),
        quantity=Cited.of([qty] if qty else []),
        uom=Cited.of([unit] if unit else []),
        rate=Cited.of([rate] if rate else []),
        total=Cited(amount.text, [amount.id]),
    )


def extract_cards(pages: list[PageLayout], lex: Lexicon, locale: Locale) -> tuple[list[CandidateLine], set[str], dict[int, list[Line]]]:
    """Returns (lines, consumed line ids, regrouped lines per page for the summary pass)."""
    rows: list[CandidateLine] = []
    consumed: set[str] = set()
    regrouped: dict[int, list[Line]] = {}
    for page in pages:
        lines = split_columns(page)
        regrouped[page.page] = lines
        for blk in blocks(lines, page):
            card = parse_card(blk, lex, locale)
            if card:
                rows.append(card)
                consumed.update(ln.id for ln in blk)
    return rows, consumed, regrouped
