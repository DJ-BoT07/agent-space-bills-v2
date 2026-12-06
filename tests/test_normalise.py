from datetime import date
from decimal import Decimal

import pytest

from app.normalise.currency import currency_from_text, minor_units
from app.normalise.dates import find_dates
from app.normalise.numbers import detect_locale, looks_numeric, parse_number, parse_percent
from app.normalise.units import normalise_unit


@pytest.mark.parametrize(
    "token, locale, expected",
    [
        ("1,504.00", "en", "1504.00"),
        ("(45.00)", "en", "-45.00"),
        ("(2,000.00)", "en", "-2000.00"),
        ("402,19", "eu", "402.19"),
        ("1.287", "eu", "1287"),
        ("1.287", "en", "1.287"),
        ("0,3125", "eu", "0.3125"),
        ("(15,00)", "eu", "-15.00"),
        ("12.40-", "en", "-12.40"),
        ("130.0000", "en", "130.0000"),
        ("18.40,", "en", "18.40"),
        ("Rs.790", "en", "790"),
        ("1.234.567,89", "en", "1234567.89"),  # the token's own format wins
    ],
)
def test_parse_number(token, locale, expected):
    parsed = parse_number(token, locale)
    assert parsed is not None
    assert parsed.value == Decimal(expected)


def test_parse_number_keeps_printed_decimals():
    assert parse_number("0.2580", "en").decimals == 4
    assert str(parse_number("0.2580", "en").value) == "0.2580"


@pytest.mark.parametrize("token", ["16%", "kWh", "GB-2026-11-558810", "@", "1,09.05.x"])
def test_not_numbers(token):
    assert not looks_numeric(token)


def test_locale_detection_eu_from_small_amounts():
    # An EU bill with only sub-1000 amounts must still be detected as EU (no 2-separator tokens).
    assert detect_locale(["35,70", "402,19", "1.287", "0,3125"]) == ("eu", True)


def test_locale_detection_en():
    assert detect_locale(["1,504.00", "650.00", "0.2580"]) == ("en", True)


def test_locale_tie_is_undecided_and_marks_ambiguous():
    locale, decided = detect_locale(["1.287"])
    assert decided is False
    assert parse_number("1.287", locale, decided).ambiguous is True


@pytest.mark.parametrize(
    "text, expected, flags",
    [
        ("Bill date: 24-Nov-2026", date(2026, 11, 24), []),
        ("Rechnungsdatum 24.11.2026", date(2026, 11, 24), ["day_first_proven"]),
        ("Date: 2026-11-25", date(2026, 11, 25), []),
        ("BILL DATE : 24-NOV-26", date(2026, 11, 24), ["two_digit_year"]),
        ("am 3. Dezember 2026", date(2026, 12, 3), []),
        ("le 5 déc. 2026", date(2026, 12, 5), []),
        ("due 12/31/2026", date(2026, 12, 31), ["month_first"]),
        ("03/04/2026", date(2026, 4, 3), ["ambiguous_day_month"]),
    ],
)
def test_find_dates(text, expected, flags):
    found = find_dates(text)
    assert found and found[0].value == expected
    assert found[0].flags == flags


def test_find_two_dates_in_period():
    found = find_dates("Zeitraum 01.08.2026 bis 31.10.2026")
    assert [d.value for d in found] == [date(2026, 8, 1), date(2026, 10, 31)]


@pytest.mark.parametrize(
    "printed, code",
    [("kWh", "KWH"), ("kW", "KW"), ("Monat", "MONTH"), ("Month", "MONTH"), ("m3", "M3"),
     ("kL", "KL"), ("Min", "MIN"), ("Trip", "TRIP"), ("EA", "EA"), ("GB", "GB"), ("furlongs", None)],
)
def test_units(printed, code):
    assert normalise_unit(printed) == code


def test_currency():
    assert currency_from_text("AMOUNT DUE (Rs.)") == "INR"
    assert currency_from_text("Devise / Currency: CAD") == "CAD"
    assert currency_from_text("Amount due $") is None  # bare $ is ambiguous
    assert minor_units("JPY") == 0 and minor_units("EUR") == 2


def test_percent():
    assert parse_percent("TVQ / QST 9.975%") == Decimal("9.975")
    assert parse_percent("MwSt 19%") == Decimal("19")


def test_day_first_evidence_ignores_two_digit_year_codes():
    from app.normalise.dates import day_first_evidence

    assert day_first_evidence(["Rechnungsdatum 24.11.2026"]) is True
    assert day_first_evidence(["Tariff code 04-25-01"]) is None
    assert day_first_evidence(["24.11.2026", "12/31/2026"]) is None  # contradicting evidence


def test_two_digit_year_slash_dates_prove_the_order():
    from app.normalise.dates import day_first_evidence

    # a US bill printing only 2-digit years: 08/29/19 can only be August 29
    assert day_first_evidence(["Payment Received 08/29/19 -$874.60"]) is False
    assert day_first_evidence(["Datum 29/08/19"]) is True
    assert day_first_evidence(["Ref 08/29/19-A", "code 10-29-19"]) is None  # parts of codes prove nothing
    assert "slash_date" in find_dates("bill prepared 09/12/19")[0].flags


@pytest.mark.parametrize("token, expected", [("($61.20)", "-61.20"), ("-$45.00", "-45.00"), ("45.00€", "45.00"),
                                             ("$1,204.50", "1204.50"), ("C$19.80", "19.80")])
def test_currency_marks_around_numbers(token, expected):
    assert parse_number(token, "en").value == Decimal(expected)


def test_dollar_country_from_addresses():
    from app.normalise.currency import dollar_country

    assert set(dollar_country(["521 FARN ST", "SOUTH, CA 90000-0000"])) == {"USD"}
    assert set(dollar_country(["1200 rue Saint-Antoine, Montreal QC H3C 1A1"])) == {"CAD"}
    assert set(dollar_country(["Level 3, 1 Pitt St, Sydney NSW 2000"])) == {"AUD"}
    assert set(dollar_country(["Toronto ON M5V 2T6", "Buffalo, NY 14201"])) == {"CAD", "USD"}  # stays ambiguous
    # INR / EUR addresses never look like a dollar country
    assert dollar_country(["Pune 411001, Maharashtra", "Rheinallee 12, 53173 Bonn", "Bengaluru - 560001"]) == {}
