"""Parsers for the values documents print: amounts, dates, VAT IDs, IBANs, currencies."""

from __future__ import annotations

import re
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation

MONTHS: dict[str, int] = {}
for _names in (
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"],
    [
        "january",
        "february",
        "march",
        "april",
        "may",
        "june",
        "july",
        "august",
        "september",
        "october",
        "november",
        "december",
    ],
    [
        "januar",
        "februar",
        "marz",
        "april",
        "mai",
        "juni",
        "juli",
        "august",
        "september",
        "oktober",
        "november",
        "dezember",
    ],
    [
        "janvier",
        "fevrier",
        "mars",
        "avril",
        "mai",
        "juin",
        "juillet",
        "aout",
        "septembre",
        "octobre",
        "novembre",
        "decembre",
    ],
):
    for _i, _n in enumerate(_names):
        MONTHS.setdefault(_n, _i + 1)
MONTHS["sept"] = 9

_AMOUNT = re.compile(
    r"(?<![\w.,])(?:[£€$]\s?)?-?\d{1,3}(?:(?:[ .,  ]\d{3})+)?(?:[.,]\d{2})(?:\s?[£€$])?(?![\d])"
    r"|(?<![\w.,])(?:[£€$]\s?)-?\d+(?![\d.,])"
)
_NUM_DATE = re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b")
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_WORD_DATE = re.compile(r"\b(\d{1,2})\.?\s+([A-Za-zÀ-ÿ]{3,10})\.?\s+(\d{4})\b")
_US_WORD_DATE = re.compile(r"\b([A-Za-z]{3,9})\.?\s+(\d{1,2}),\s+(\d{4})\b")
VAT_ID = re.compile(r"\b(GB\s?\d{9}|DE\s?\d{9}|FR\s?[0-9A-Z]{2}\s?\d{9})\b")
IBAN = re.compile(r"\b([A-Z]{2}\d{2}[A-Z0-9]{11,30})\b")
_PERCENT = re.compile(r"(\d{1,2}(?:[.,]\d{1,2})?)\s?%")


def fold(text: str) -> str:
    """Lowercase without accents ("Échéance" -> "echeance"), for label matching."""
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(c for c in nfkd if not unicodedata.combining(c)).lower()


def parse_amount(text: str) -> Decimal | None:
    """Read a money amount in any of 1,234.56 / 1.234,56 / 1 234,56 / £1234.56 notations."""
    digits = re.sub(r"[^\d.,\-]", "", text.replace(" ", " ").replace(" ", " "))
    if not re.search(r"\d", digits):
        return None
    # The decimal mark is the last separator followed by exactly two digits.
    m = re.search(r"[.,](\d{2})$", digits)
    if m:
        whole = re.sub(r"[.,]", "", digits[: m.start()])
        number = f"{whole}.{m.group(1)}"
    else:
        number = re.sub(r"[.,]", "", digits)
    try:
        return Decimal(number)
    except InvalidOperation:
        return None


def find_amounts(text: str) -> list[tuple[Decimal, str]]:
    """Every amount in the text with the exact text it came from."""
    out = []
    for m in _AMOUNT.finditer(text):
        value = parse_amount(m.group(0))
        if value is not None:
            out.append((value, m.group(0)))
    return out


def parse_quantity(text: str) -> Decimal | None:
    """Parse a quantity: integer or decimal with either mark; None if the text is not a number."""
    t = text.strip().replace(",", ".")
    if not re.fullmatch(r"\d{1,5}(?:\.\d{1,3})?", t):
        return None
    return Decimal(t)


def _make(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def find_dates(text: str) -> list[tuple[date, str]]:
    """Every date in the text (day-first numeric dates, ISO, written months in EN/DE/FR)."""
    found: list[tuple[int, date, str]] = []
    for m in _ISO_DATE.finditer(text):
        if d := _make(int(m.group(1)), int(m.group(2)), int(m.group(3))):
            found.append((m.start(), d, m.group(0)))
    for m in _NUM_DATE.finditer(text):
        if d := _make(int(m.group(3)), int(m.group(2)), int(m.group(1))):  # day first (EU/UK)
            found.append((m.start(), d, m.group(0)))
    for m in _WORD_DATE.finditer(text):
        month = MONTHS.get(fold(m.group(2)).rstrip("."))
        if month and (d := _make(int(m.group(3)), month, int(m.group(1)))):
            found.append((m.start(), d, m.group(0)))
    for m in _US_WORD_DATE.finditer(text):
        month = MONTHS.get(fold(m.group(1)))
        if month and (d := _make(int(m.group(3)), month, int(m.group(2)))):
            found.append((m.start(), d, m.group(0)))
    return [(d, raw) for _, d, raw in sorted(found, key=lambda x: x[0])]


def parse_date(text: str) -> date | None:
    """Return the first date in the text."""
    dates = find_dates(text)
    return dates[0][0] if dates else None


def find_vat_id(text: str) -> str | None:
    """Return the first EU/UK VAT registration number, without spaces."""
    m = VAT_ID.search(text.upper())
    return m.group(1).replace(" ", "") if m else None


def find_percent(text: str) -> Decimal | None:
    """Find a percentage such as "19 %" or "20%"."""
    m = _PERCENT.search(text)
    return Decimal(m.group(1).replace(",", ".")) if m else None


def find_currency(text: str) -> str | None:
    """Return the currency named or symbolised in the text."""
    for sign, code in (("€", "EUR"), ("£", "GBP"), ("$", "USD")):
        if sign in text:
            return code
    m = re.search(r"\b(EUR|GBP|USD)\b", text)
    return m.group(1) if m else None


def find_int(pattern: str, text: str) -> int | None:
    """Return the first integer captured by `pattern` in folded text."""
    m = re.search(pattern, fold(text))
    return int(m.group(1)) if m else None


def is_amount(text: str) -> bool:
    """Whether the whole text is one money amount (a table cell), not text containing digits."""
    return _AMOUNT.fullmatch(text.strip()) is not None
