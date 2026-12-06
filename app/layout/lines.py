"""Group words into lines, split lines into segments, and split side-by-side columns.

All thresholds are relative to the page (width, median word height), never absolute
points, so they carry over between PDF points and OCR pixels.
"""

from __future__ import annotations

from collections import Counter
from statistics import median

from app.layout.types import Line, Word

SEPARATOR_TOKENS = {"·", "•", "|", "¦"}


def _core(band: list[Word]) -> tuple[float, float]:
    """A band's vertical extent: the median top and bottom of its words. A union of all
    boxes would grow with every word and chain neighbouring rows together (a sidebar
    printed half a line lower than the main column bridges every row into one)."""
    return median(w.top for w in band), median(w.bottom for w in band)


def group_lines(words: list[Word], page: int, start: int = 0) -> list[Line]:
    """A word joins a line when it overlaps the line's core by at least half the smaller
    height. Tiny glyphs (bullets, rules) join the line whose core holds their centre."""
    if not words:
        return []
    mh = median_height(words)
    tiny = [w for w in words if w.height < 0.4 * mh]
    normal = sorted((w for w in words if w.height >= 0.4 * mh), key=lambda w: (w.top, w.x0))
    bands: list[list[Word]] = []
    for w in normal:
        home = None
        for band in reversed(bands[-4:]):  # only nearby bands can overlap
            top, bottom = _core(band)
            overlap = min(bottom, w.bottom) - max(top, w.top)
            if overlap >= 0.5 * min(bottom - top, w.height):
                home = band
                break
        if home is None:
            bands.append([w])
        else:
            home.append(w)
    for w in tiny:
        # a bullet may sit inside two rows' cores (its own, offset row and the main one):
        # it belongs to the row whose nearest word is horizontally closest
        cands = [b for b in bands if _core(b)[0] - 1 <= w.yc <= _core(b)[1] + 1]
        home = min(cands, key=lambda b: min(max(x.x0 - w.x1, w.x0 - x.x1, 0) for x in b), default=None)
        if home is None:
            bands.append([w])
        else:
            home.append(w)
    bands.sort(key=lambda b: min(x.top for x in b))
    return [
        Line(id=f"p{page}l{start + i}", page=page, words=sorted(b, key=lambda w: w.x0))
        for i, b in enumerate(bands)
    ]


def median_height(words: list[Word]) -> float:
    return median(w.height for w in words) if words else 1.0


def segments(line: Line, page_width: float, gap_ratio: float = 0.09) -> list[list[Word]]:
    """Split a line at wide horizontal gaps and at separator glyphs like '·'.

    A header line such as `Herr Jonas Albrecht ............ Rechnung Nr. SRA-1` becomes two
    segments, so a label only ever reads the value printed next to it.
    """
    out: list[list[Word]] = []
    cur: list[Word] = []
    prev: Word | None = None
    for w in line.words:
        if w.text in SEPARATOR_TOKENS:
            if cur:
                out.append(cur)
            cur, prev = [], None
            continue
        if prev is not None and (w.x0 - prev.x1) > gap_ratio * page_width:
            out.append(cur)
            cur = []
        cur.append(w)
        prev = w
    if cur:
        out.append(cur)
    return out


def find_column_gutter(words: list[Word], page_width: float) -> tuple[float, float, float] | None:
    """Find a vertical whitespace channel splitting part of the page into two text columns.

    Returns (gutter_x, band_top, band_bottom) or None. Rows are y-buckets; for each
    candidate x we take each vertical run of rows that no word crosses. A real column
    edge has text on its right starting at the same x on many rows, so runs are scored
    by that alignment first (a gap between a label and its amount is not aligned), then
    by the number of rows with text on both sides. Used only for card / key-value layouts.
    """
    if len(words) < 10:
        return None
    h = median_height(words)
    rows: dict[int, list[Word]] = {}
    for w in words:
        rows.setdefault(int(w.yc // (h * 1.2)), []).append(w)
    keys = sorted(rows)
    bucket = 0.01 * page_width
    best: tuple[int, int, float, float, float] | None = None  # (aligned, both, x, top, bottom)
    step = page_width / 200
    x = 0.3 * page_width
    while x <= 0.7 * page_width:
        run: list[list[Word]] = []
        for k in keys + [None]:
            ws = rows[k] if k is not None else None
            if ws is None or any(w.x0 < x < w.x1 for w in ws):
                both = [r for r in run if any(w.x1 <= x for w in r) and any(w.x0 >= x for w in r)]
                if len(both) >= 4:
                    starts = Counter(round(min(w.x0 for w in r if w.x0 >= x) / bucket) for r in both)
                    aligned = starts.most_common(1)[0][1]
                    top = min(w.top for r in both for w in r)
                    bottom = max(w.bottom for r in both for w in r)
                    cand = (aligned, len(both), x, top, bottom)
                    if best is None or cand[:2] > best[:2]:
                        best = cand
                run = []
                continue
            run.append(ws)
        x += step
    if best is None:
        return None
    return (best[2], best[3], best[4])
