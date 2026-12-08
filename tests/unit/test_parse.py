from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from idp.extraction.parse import (
    find_amounts,
    find_currency,
    find_dates,
    find_percent,
    find_vat_id,
    is_amount,
    parse_amount,
    parse_date,
    parse_quantity,
)


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("1.234,56 €", Decimal("1234.56")),
        ("€1,234.56", Decimal("1234.56")),
        ("1 234,56", Decimal("1234.56")),
        ("£ 29.60", Decimal("29.60")),
        ("-12.50", Decimal("-12.50")),
        ("no number", None),
    ],
)
def test_parse_amount(text: str, value: Decimal | None) -> None:
    assert parse_amount(text) == value


def test_find_amounts_ignores_percentages_and_keeps_order() -> None:
    found = [a for a, _ in find_amounts("VAT 20 % on 1.171,00 € = 222,49 €")]
    assert found[-1] == Decimal("222.49")
    assert Decimal("20") not in found


@pytest.mark.parametrize(
    ("text", "value"),
    [("9", Decimal("9")), ("2,5", Decimal("2.5")), ("1.000", Decimal("1.000")), ("A4", None)],
)
def test_parse_quantity(text: str, value: Decimal | None) -> None:
    assert parse_quantity(text) == value


def test_is_amount_needs_the_whole_text() -> None:
    assert is_amount("1.171,00")
    assert not is_amount("A4 paper 5")


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("2026-07-05", date(2026, 7, 5)),
        ("05.07.2026", date(2026, 7, 5)),
        ("12/09/2026", date(2026, 9, 12)),
        ("4 Sep 2025", date(2025, 9, 4)),
        ("19 octobre 2026", date(2026, 10, 19)),
        ("3. März 2026", date(2026, 3, 3)),
        ("March 3, 2026", date(2026, 3, 3)),
        ("31.02.2026", None),
    ],
)
def test_parse_date(text: str, value: date | None) -> None:
    assert parse_date(text) == value


def test_find_dates_returns_all() -> None:
    assert len(find_dates("from 01.02.2026 to 03.04.2026")) == 2


def test_vat_percent_currency() -> None:
    assert find_vat_id("USt-ID DE 900311201") == "DE900311201"
    assert find_vat_id("no id") is None
    assert find_percent("Umsatzsteuer 19 %") == Decimal("19")
    assert find_percent("none") is None
    assert find_currency("Total £29.60") == "GBP"
    assert find_currency("Total 10 EUR") == "EUR"
    assert find_currency("nothing") is None
