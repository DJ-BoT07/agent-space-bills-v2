"""Number parsing with a per-document locale decided by evidence, never by guessing.

`1.287` is 1287 on a German bill and 1.287 on an English one. We count the tokens whose
format is unambiguous (`402,19`, `0,3125`, `1,504.00`, `0.2580`), let the majority decide,
and report a tie so the caller can lower confidence.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Literal

Locale = Literal["en", "eu"]

# currency marks before the digits, also inside a bracket or after a sign: '($61.20)', '-$4', 'Rs.790'
_CURRENCY_STRIP = re.compile(r"^([(\-−+]?)\s*(?:rs\.?|inr|eur|usd|cad|gbp|chf|aud|c\$|us\$|[₹€$£])\s*", re.I)
_CURRENCY_SUFFIX = re.compile(r"\s*(?:[₹€$£]|eur|usd|cad|inr)(\)?)$", re.I)  # '45.00€', '(12.00 EUR)'

# digits with optional grouping, optional decimals, optional sign/brackets/CR
_BODY = (
    r"(?P<body>\d{1,2}(?:,\d{2})+,\d{3}(?:\.\d+)?"  # Indian grouping: 1,23,456.78
    r"|\d{1,3}(?:[., ' ]\d{3})+(?:[.,]\d+)?"  # 1,504.00 / 1.287 / 1.234,56
    r"|\d+(?:[.,]\d+)?)"
)
NUMBER_RE = re.compile(
    r"^(?:\((?P<sign_b>[-+−])?" + _BODY.replace("body", "bbody") + r"\)"  # (45.00): brackets must balance
    r"|(?P<sign>[-+−])?" + _BODY + r"(?P<trail>-|\s?cr)?)$",
    re.I,
)


@dataclass(frozen=True)
class ParsedNumber:
    value: Decimal
    ambiguous: bool  # the locale had to be assumed for this token
    decimals: int  # digits after the decimal separator, as printed


def clean_token(token: str) -> str:
    """Strip currency marks and trailing punctuation: 'USD 18.40,' -> '18.40'."""
    t = token.strip()
    t = _CURRENCY_STRIP.sub(lambda m: m.group(1), t).strip()
    t = _CURRENCY_SUFFIX.sub(lambda m: m.group(1) or "", t).strip()
    while t and t[-1] in ",;:":
        t = t[:-1]
    if t.endswith(".") and NUMBER_RE.match(t[:-1]):  # sentence full stop: '1059.05.'
        t = t[:-1]
    return t


def _body(m: re.Match) -> str:
    return m.group("bbody") or m.group("body")


def _groups_ok(body: str) -> bool:
    """With one separator character used more than once, it can only be a thousands
    separator, so every group after the first must have exactly 3 digits."""
    for sep in ".,":
        other = "," if sep == "." else "."
        if body.count(sep) > 1 and other not in body:
            groups = body.split(sep)
            if not all(len(g) == 3 for g in groups[1:]) and not (sep == "," and _indian(body)):
                return False
    return True


def _indian(body: str) -> bool:
    return bool(re.fullmatch(r"\d{1,2}(?:,\d{2})+,\d{3}", body))


def looks_numeric(token: str) -> bool:
    return bool(NUMBER_RE.match(clean_token(token)))


def _vote(body: str) -> Locale | None:
    """Which locale does this token's own format prove? None if it proves nothing."""
    has_dot, has_comma = "." in body, "," in body
    if has_dot and has_comma:
        return "en" if body.rfind(".") > body.rfind(",") else "eu"
    if not (has_dot or has_comma):
        return None
    sep = "." if has_dot else ","
    tail = body.rsplit(sep, 1)[1]
    if body.count(sep) > 1:  # 1.234.567 or 1,23,456 -> sep is a thousands separator
        return "eu" if sep == "." else "en"
    if len(tail) == 3:
        return None  # 1.287 / 1,287: could be either
    return "en" if sep == "." else "eu"


def detect_locale(tokens: list[str]) -> tuple[Locale, bool]:
    """Return (locale, decided). `decided` is False on a tie or with no evidence."""
    votes: Counter[str] = Counter()
    for tok in tokens:
        m = NUMBER_RE.match(clean_token(tok))
        if m:
            v = _vote(_body(m))
            if v:
                votes[v] += 1
    if votes["en"] == votes["eu"]:
        return "en", False
    return ("en" if votes["en"] > votes["eu"] else "eu"), True


def parse_number(token: str, locale: Locale, locale_decided: bool = True) -> ParsedNumber | None:
    m = NUMBER_RE.match(clean_token(token))
    if not m:
        return None
    if re.match(r"^0\d", _body(m)):
        return None  # '018.30': a fragment, not a printed amount
    if not _groups_ok(_body(m)):
        return None  # '1.059.05': a misread separator, not 105905
    body = _body(m).replace(" ", "").replace("'", "").replace(" ", "")
    own = _vote(body)
    dec_sep = "." if locale == "en" else ","
    grp_sep = "," if locale == "en" else "."
    if own == "en":
        dec_sep, grp_sep = ".", ","
    elif own == "eu":
        dec_sep, grp_sep = ",", "."
    ambiguous = own is None and ("." in body or "," in body) and not locale_decided
    normal = body.replace(grp_sep, "").replace(dec_sep, ".")
    try:
        value = Decimal(normal)
    except InvalidOperation:
        return None
    decimals = len(normal.split(".")[1]) if "." in normal else 0
    negative = bool(m.group("bbody")) or (m.group("sign") in ("-", "−")) or bool(m.group("trail"))
    if m.group("bbody") and m.group("sign_b") in ("-", "−"):
        negative = True  # (-45.00) is still a credit
    if negative:
        value = -value
    return ParsedNumber(value=value, ambiguous=ambiguous, decimals=decimals)


PERCENT_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s?%")


def parse_percent(text: str) -> Decimal | None:
    m = PERCENT_RE.search(text)
    if not m:
        return None
    return Decimal(m.group(1).replace(",", "."))
