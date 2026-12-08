"""Labels and number/date formats of the three document languages."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

MONTHS = {
    "en": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
    "de": [
        "Januar",
        "Februar",
        "März",
        "April",
        "Mai",
        "Juni",
        "Juli",
        "August",
        "September",
        "Oktober",
        "November",
        "Dezember",
    ],
    "fr": [
        "janvier",
        "février",
        "mars",
        "avril",
        "mai",
        "juin",
        "juillet",
        "août",
        "septembre",
        "octobre",
        "novembre",
        "décembre",
    ],
}

# Two label variants per language: layouts pick one, so extraction cannot rely on one wording.
INVOICE_LABELS: dict[str, list[dict[str, str]]] = {
    "en": [
        {
            "title": "INVOICE",
            "number": "Invoice No.",
            "date": "Invoice date",
            "due": "Due date",
            "bill_to": "Bill to",
            "desc": "Description",
            "qty": "Qty",
            "unit": "Unit price",
            "amount": "Amount",
            "subtotal": "Subtotal",
            "tax": "VAT {rate}%",
            "total": "Total due",
            "vat_id": "VAT No.",
            "iban": "IBAN",
            "terms": "Payment terms: {days} days net.",
        },
        {
            "title": "Tax Invoice",
            "number": "Invoice #",
            "date": "Date",
            "due": "Payment due",
            "bill_to": "Invoice to",
            "desc": "Item",
            "qty": "Quantity",
            "unit": "Rate",
            "amount": "Line total",
            "subtotal": "Net amount",
            "tax": "VAT @ {rate}%",
            "total": "Amount due",
            "vat_id": "VAT Reg. No.",
            "iban": "IBAN",
            "terms": "Please pay within {days} days.",
        },
    ],
    "de": [
        {
            "title": "RECHNUNG",
            "number": "Rechnungsnr.",
            "date": "Rechnungsdatum",
            "due": "Fällig am",
            "bill_to": "Rechnung an",
            "desc": "Beschreibung",
            "qty": "Menge",
            "unit": "Einzelpreis",
            "amount": "Betrag",
            "subtotal": "Zwischensumme",
            "tax": "MwSt. {rate} %",
            "total": "Gesamtbetrag",
            "vat_id": "USt-IdNr.",
            "iban": "IBAN",
            "terms": "Zahlbar innerhalb von {days} Tagen ohne Abzug.",
        },
        {
            "title": "Rechnung",
            "number": "Rechnungsnummer",
            "date": "Datum",
            "due": "Zahlungsziel",
            "bill_to": "Empfänger",
            "desc": "Leistung",
            "qty": "Anzahl",
            "unit": "Preis",
            "amount": "Gesamt",
            "subtotal": "Nettobetrag",
            "tax": "Umsatzsteuer {rate} %",
            "total": "Rechnungsbetrag",
            "vat_id": "USt-ID",
            "iban": "IBAN",
            "terms": "Bitte überweisen Sie den Betrag innerhalb von {days} Tagen.",
        },
    ],
    "fr": [
        {
            "title": "FACTURE",
            "number": "N° de facture",
            "date": "Date de facture",
            "due": "Échéance",
            "bill_to": "Facturé à",
            "desc": "Désignation",
            "qty": "Qté",
            "unit": "Prix unitaire",
            "amount": "Montant",
            "subtotal": "Total HT",
            "tax": "TVA {rate} %",
            "total": "Total TTC",
            "vat_id": "N° TVA",
            "iban": "IBAN",
            "terms": "Paiement à {days} jours.",
        },
        {
            "title": "Facture",
            "number": "Facture n°",
            "date": "Date",
            "due": "Date d'échéance",
            "bill_to": "Client",
            "desc": "Description",
            "qty": "Quantité",
            "unit": "PU HT",
            "amount": "Total ligne",
            "subtotal": "Montant HT",
            "tax": "TVA ({rate} %)",
            "total": "Net à payer",
            "vat_id": "TVA intracom.",
            "iban": "IBAN",
            "terms": "Règlement sous {days} jours.",
        },
    ],
}

TAX_RATES = {"GB": Decimal(20), "DE": Decimal(19), "FR": Decimal(20)}
CURRENCY_SIGN = {"GBP": "£", "EUR": "€", "USD": "$"}


def fmt_amount(value: Decimal, lang: str) -> str:
    """Format money the way the language writes it (1,234.50 / 1.234,50 / 1 234,50)."""
    text = f"{value.quantize(Decimal('0.01')):,.2f}"
    if lang == "de":
        return text.replace(",", "_").replace(".", ",").replace("_", ".")
    if lang == "fr":
        return text.replace(",", " ").replace(".", ",")
    return text


def fmt_money(value: Decimal, currency: str, lang: str) -> str:
    """Amount with its currency, placed as the language does."""
    sign = CURRENCY_SIGN.get(currency, currency)
    if lang == "en":
        return f"{sign}{fmt_amount(value, lang)}"
    return f"{fmt_amount(value, lang)} {sign}"


def fmt_qty(value: Decimal, lang: str) -> str:
    """Quantities: integers plain, fractions with the language's decimal mark."""
    if value == value.to_integral_value():
        return str(int(value))
    text = f"{value.normalize():f}"
    return text.replace(".", ",") if lang in ("de", "fr") else text


def fmt_date(value: date, lang: str, style: int = 0) -> str:
    """Write a date in one of the language's common styles."""
    if lang == "en":
        if style == 0:
            return f"{value.day} {MONTHS['en'][value.month - 1]} {value.year}"
        return value.strftime("%d/%m/%Y")
    if lang == "de":
        if style == 0:
            return value.strftime("%d.%m.%Y")
        return f"{value.day}. {MONTHS['de'][value.month - 1]} {value.year}"
    if style == 0:
        return value.strftime("%d/%m/%Y")
    return f"{value.day} {MONTHS['fr'][value.month - 1]} {value.year}"


# Wording the extraction rules were never written for: the "letter" layout uses it to measure
# how the system copes with an unseen supplier format (held out from rule development).
HELD_OUT_LABELS: dict[str, dict[str, str]] = {
    "en": {
        "title": "Statement of charges",
        "number": "Our reference",
        "date": "Issued",
        "due": "Settle by",
        "bill_to": "Charged to",
        "desc": "Article",
        "qty": "Units",
        "unit": "Each",
        "amount": "Sum",
        "subtotal": "Before tax",
        "tax": "Sales tax {rate}%",
        "total": "Balance to pay",
        "vat_id": "Tax registration",
        "iban": "Bank account",
        "terms": "Settlement expected within {days} days.",
    },
    "de": {
        "title": "Abrechnung",
        "number": "Belegnummer",
        "date": "Ausgestellt",
        "due": "Zu zahlen bis",
        "bill_to": "Kunde",
        "desc": "Position",
        "qty": "Stück",
        "unit": "Je",
        "amount": "Summe",
        "subtotal": "Netto",
        "tax": "Steuer {rate} %",
        "total": "Endbetrag",
        "vat_id": "Steuernummer",
        "iban": "Konto",
        "terms": "Ausgleich innerhalb von {days} Tagen erbeten.",
    },
    "fr": {
        "title": "Relevé",
        "number": "Référence",
        "date": "Émise le",
        "due": "À régler avant",
        "bill_to": "Destinataire",
        "desc": "Article",
        "qty": "Unités",
        "unit": "PU",
        "amount": "Somme",
        "subtotal": "Hors taxes",
        "tax": "Taxe {rate} %",
        "total": "Solde à payer",
        "vat_id": "Identifiant fiscal",
        "iban": "Compte",
        "terms": "Règlement attendu sous {days} jours.",
    },
}
