"""Currency codes from printed text. A bare '$' is ambiguous and maps to None."""

from __future__ import annotations

import re

ISO_CODES = {
    "INR", "EUR", "USD", "CAD", "GBP", "CHF", "AUD", "NZD", "JPY", "SGD", "AED", "SAR",
    "ZAR", "SEK", "NOK", "DKK", "PLN", "CZK", "HUF", "BRL", "MXN", "CNY", "HKD", "LKR",
    "NPR", "BDT", "PKR", "IDR", "MYR", "THB", "PHP", "KRW",
}
SYMBOLS = {"₹": "INR", "€": "EUR", "£": "GBP", "¥": "JPY", "C$": "CAD", "CA$": "CAD", "A$": "AUD", "US$": "USD"}
_RS_RE = re.compile(r"(?<![a-z])(rs\.?|inr)(?![a-z])", re.I)
_ISO_RE = re.compile(r"(?<![A-Za-z])(" + "|".join(sorted(ISO_CODES)) + r")(?![A-Za-z])")


def iso_codes_in(text: str) -> list[str]:
    return _ISO_RE.findall(text)


def currency_from_text(text: str) -> str | None:
    """Best explicit currency in a snippet: ISO code > known symbol > 'Rs.'. Bare '$' -> None."""
    codes = iso_codes_in(text)
    if codes:
        return codes[0]
    for sym in sorted(SYMBOLS, key=len, reverse=True):
        if sym in text:
            return SYMBOLS[sym]
    if _RS_RE.search(text):
        return "INR"
    return None


MINOR_UNITS = {"JPY": 0, "KRW": 0, "IDR": 0}


def minor_units(code: str | None) -> int:
    return MINOR_UNITS.get(code or "", 2)


# --- a bare '$' resolved from where the parties are ----------------------------------
# Only used when the bill prints '$' and nothing else names the currency. Each pattern is a
# postal-address form specific to one dollar country; a bill whose addresses point to more
# than one of them stays ambiguous (null + review), never a guess.
_US_STATES = (
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ "
    "NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY PR"
).split()
COUNTRY_EVIDENCE: list[tuple[str, re.Pattern]] = [
    ("USD", re.compile(r"(?<![A-Za-z])(" + "|".join(_US_STATES) + r"),?\s+\d{5}(?:-\d{4})?(?![\d-])")),
    ("USD", re.compile(r"(?<![A-Za-z])(United States|U\.S\.A\.|USA)(?![A-Za-z])")),
    ("CAD", re.compile(r"(?<![A-Za-z0-9])[ABCEGHJ-NPRSTVXY]\d[ABCEGHJ-NPRSTV-Z] ?\d[ABCEGHJ-NPRSTV-Z]\d(?![A-Za-z0-9])")),
    ("CAD", re.compile(r"(?<![A-Za-z])Canada(?![A-Za-z])")),
    ("AUD", re.compile(r"(?<![A-Za-z])(NSW|VIC|QLD|TAS|ACT)\s+\d{4}(?!\d)")),
    ("AUD", re.compile(r"(?<![A-Za-z])Australia(?![A-Za-z])")),
]
BARE_DOLLAR = re.compile(r"(?<![A-Za-z])\$")  # '$' not part of 'C$' / 'US$' / 'A$'


def dollar_country(texts: list[str]) -> dict[str, list[int]]:
    """Which dollar currency the addresses in `texts` point to: {code: [indexes of texts]}."""
    found: dict[str, list[int]] = {}
    for i, t in enumerate(texts):
        for code, pat in COUNTRY_EVIDENCE:
            if pat.search(t):
                found.setdefault(code, []).append(i)
    return found
