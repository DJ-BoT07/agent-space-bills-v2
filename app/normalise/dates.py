"""Date parsing to ISO 8601. ISO first, then day-first, with EN/DE/FR month names.

Flags returned with each date say what had to be assumed (2-digit year, ambiguous
day/month order), so confidence can drop instead of the date being silently guessed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from app.normalise.text import fold

MONTHS: dict[str, int] = {}
for num, names in {
    1: "jan january januar janv janvier jaen jaenner",
    2: "feb february februar fev fevr fevrier",
    3: "mar march maerz mars",
    4: "apr april avr avril",
    5: "may mai",
    6: "jun june juni juin",
    7: "jul july juli juil juillet",
    8: "aug august aout",
    9: "sep sept september septembre",
    10: "oct october okt oktober octobre",
    11: "nov november novembre",
    12: "dec december dez dezember decembre",
}.items():
    for n in names.split():
        MONTHS[n] = num

_MONTH_ALT = "|".join(sorted(MONTHS, key=len, reverse=True))

ISO_RE = re.compile(r"(?<!\d)(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?!\d)")
NUMERIC_RE = re.compile(r"(?<!\d)(\d{1,2})[./-](\d{1,2})[./-](\d{4}|\d{2})(?!\d)")
DAY_MONTH_RE = re.compile(rf"(?<![\w])(\d{{1,2}})\.?[\s\-/.]*({_MONTH_ALT})\.?[\s\-/.,]*(\d{{4}}|\d{{2}})(?![\w])")
MONTH_DAY_RE = re.compile(rf"(?<![\w])({_MONTH_ALT})\.?\s+(\d{{1,2}}),?\s+(\d{{4}}|\d{{2}})(?![\w])")


@dataclass
class ParsedDate:
    value: date
    start: int  # span in the (folded) text
    end: int
    flags: list[str] = field(default_factory=list)


def _year(y: str, flags: list[str]) -> int:
    if len(y) == 2:
        flags.append("two_digit_year")
        return 2000 + int(y)
    return int(y)


def day_first_evidence(texts: list[str]) -> bool | None:
    """True if the document proves day-first (a numeric date like 24.11.2026), False if it
    proves month-first (12/31/2026), None with no evidence or contradicting evidence."""
    day_first = month_first = False
    for t in texts:
        for d in find_dates(t):
            if "two_digit_year" in d.flags and "slash_date" not in d.flags:
                continue  # codes like 04-25-01 must not count as evidence; 08/29/19 does
            day_first |= "day_first_proven" in d.flags
            month_first |= "month_first" in d.flags
    if day_first == month_first:
        return None
    return day_first


def find_dates(text: str) -> list[ParsedDate]:
    """All dates in `text`, in order of appearance."""
    t = fold(text)
    found: list[ParsedDate] = []
    taken: list[tuple[int, int]] = []

    def free(a: int, b: int) -> bool:
        return all(b <= s or a >= e for s, e in taken)

    def add(d: date, a: int, b: int, flags: list[str]) -> None:
        found.append(ParsedDate(d, a, b, flags))
        taken.append((a, b))

    for m in ISO_RE.finditer(t):
        try:
            add(date(int(m[1]), int(m[2]), int(m[3])), m.start(), m.end(), [])
        except ValueError:
            pass
    for m in DAY_MONTH_RE.finditer(t):
        if free(m.start(), m.end()):
            flags: list[str] = []
            try:
                add(date(_year(m[3], flags), MONTHS[m[2]], int(m[1])), m.start(), m.end(), flags)
            except ValueError:
                pass
    for m in MONTH_DAY_RE.finditer(t):
        if free(m.start(), m.end()):
            flags = []
            try:
                add(date(_year(m[3], flags), MONTHS[m[1]], int(m[2])), m.start(), m.end(), flags)
            except ValueError:
                pass
    for m in NUMERIC_RE.finditer(t):
        if not free(m.start(), m.end()):
            continue
        flags = []
        a, b = int(m[1]), int(m[2])
        year = _year(m[3], flags)
        before = t[m.start() - 1] if m.start() > 0 else " "
        after = t[m.end()] if m.end() < len(t) else " "
        if "two_digit_year" in flags and m[0].count("/") == 2 and before not in "-/.:" and after not in "-/.":
            flags.append("slash_date")  # a stand-alone d/m/y date, not part of a code
        if a > 12 and b <= 12:
            day, month = a, b
            flags.append("day_first_proven")
        elif b > 12 and a <= 12:
            day, month = b, a  # unambiguous US order
            flags.append("month_first")
        else:
            day, month = a, b  # day-first by default
            if a != b:
                flags.append("ambiguous_day_month")
        try:
            add(date(year, month, day), m.start(), m.end(), flags)
        except ValueError:
            pass
    return sorted(found, key=lambda d: d.start)
