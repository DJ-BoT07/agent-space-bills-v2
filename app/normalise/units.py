"""Map printed units to the brief's codes. Unknown units map to None (and get flagged)."""

from __future__ import annotations

from app.normalise.text import fold

UNIT_MAP: dict[str, str] = {}
for code, spellings in {
    "KWH": "kwh kw-h kwhr kilowatt-hour kilowatt-hours",
    "KW": "kw kilowatt kilowatts kva",
    "KL": "kl kilolitre kilolitres kiloliter kiloliters",
    "M3": "m3 m³ cbm cubic-metre cubic-meter cum",
    "GB": "gb gigabyte gigabytes",
    "MIN": "min mins minute minutes minuten",
    "SMS": "sms",
    "MONTH": "month months mo monat monate mois mth",
    "DAY": "day days tag tage jour jours",
    "TRIP": "trip trips",
    "EA": "ea each nos no unit units stk stueck piece pcs pc",
}.items():
    for s in spellings.split():
        UNIT_MAP[s] = code

# Words that are units only when they follow a quantity (never treated as units alone).
_WEAK = {"no", "unit", "units", "mo", "pc"}


def normalise_unit(printed: str | None) -> str | None:
    if not printed:
        return None
    key = fold(printed).strip().strip(".,;:()").replace(" ", "-")
    return UNIT_MAP.get(key)


def is_unit_token(token: str, strict: bool = True) -> bool:
    key = fold(token).strip().strip(".,;:()")
    if strict and key in _WEAK:
        return False
    return key in UNIT_MAP
