"""Fictional suppliers, products and the buyer the synthetic documents are made for."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

DATA = Path(__file__).resolve().parents[3] / "data"
BUYER = {
    "name": "Alder & Finch Studio GmbH",
    "lines": ["Alder & Finch Studio GmbH", "Gartenstraße 14", "10115 Berlin", "Germany"],
}
FOOTER = "Synthetic document · every company and person is fictional"


@dataclass(frozen=True)
class Supplier:
    """A supplier as the documents print it."""

    supplier_id: str
    name: str
    vat_id: str
    iban: str
    country: str
    currency: str
    language: str
    category: str
    known: bool = True

    @property
    def address(self) -> list[str]:
        """Return a fictional postal address in the supplier's country."""
        street = {"GB": "14 Harbour Row", "DE": "Lindenallee 7", "FR": "12 rue des Tanneurs"}
        city = {"GB": "Bristol BS1 4XE", "DE": "20095 Hamburg", "FR": "69002 Lyon"}
        country = {"GB": "United Kingdom", "DE": "Deutschland", "FR": "France"}
        return [street[self.country], city[self.country], country[self.country]]


def load_suppliers() -> list[Supplier]:
    """Read the master list the app also matches against."""
    with (DATA / "suppliers.csv").open(encoding="utf-8") as fh:
        rows: list[dict[str, Any]] = list(csv.DictReader(fh))
    return [Supplier(**row) for row in rows]


# Suppliers that are *not* in the master list (the app must flag them).
UNKNOWN = [
    Supplier(
        "-",
        "Quillfeather Trading Ltd",
        "GB900998811",
        "GB12MIDL40051512345678",
        "GB",
        "GBP",
        "en",
        "office",
        known=False,
    ),
    Supplier(
        "-",
        "Rheinwerk Montage GmbH",
        "DE900887766",
        "DE44500105175407324931",
        "DE",
        "EUR",
        "de",
        "electrical",
        known=False,
    ),
]

CATALOG: dict[str, dict[str, list[tuple[str, Decimal]]]] = {
    "office": {
        "en": [
            ("A4 copy paper, 5 reams", Decimal("21.90")),
            ("Gel pens, box of 12", Decimal("8.40")),
            ("Desk organiser, oak", Decimal("34.00")),
            ("Lever arch files", Decimal("2.75")),
            ("Whiteboard markers, 4 pack", Decimal("5.20")),
        ],
        "fr": [
            ("Ramette papier A4", Decimal("4.90")),
            ("Classeur à levier", Decimal("3.10")),
            ("Stylos gel, boîte de 12", Decimal("9.60")),
            ("Agrafeuse de bureau", Decimal("17.50")),
            ("Post-it, lot de 6", Decimal("7.80")),
        ],
    },
    "print": {
        "de": [
            ("Visitenkarten, 500 Stk.", Decimal("49.00")),
            ("Flyer A5, 1.000 Stk.", Decimal("129.00")),
            ("Plakat A1, matt", Decimal("18.50")),
            ("Briefpapier, 250 Blatt", Decimal("74.00")),
            ("Broschüre, 16 Seiten", Decimal("3.40")),
        ],
    },
    "lighting": {
        "fr": [
            ("Suspension laiton", Decimal("240.00")),
            ("Lampe de bureau LED", Decimal("89.00")),
            ("Ampoule filament E27", Decimal("6.50")),
            ("Installation sur site", Decimal("65.00")),
        ],
    },
    "saas": {
        "en": [
            ("Team plan, monthly seat", Decimal("12.00")),
            ("Storage add-on, 1 TB", Decimal("8.00")),
            ("Priority support", Decimal("150.00")),
            ("Onboarding session", Decimal("320.00")),
        ],
    },
    "catering": {
        "de": [
            ("Mittagsbuffet pro Person", Decimal("18.90")),
            ("Kaffee und Gebäck", Decimal("6.50")),
            ("Getränkepauschale", Decimal("4.20")),
            ("Servicepersonal pro Stunde", Decimal("32.00")),
        ],
    },
    "courier": {
        "en": [
            ("Same-day courier, zone 1", Decimal("18.00")),
            ("Next-day parcel", Decimal("9.50")),
            ("Fuel surcharge", Decimal("2.40")),
            ("Pallet delivery", Decimal("85.00")),
        ],
    },
    "electrical": {
        "de": [
            ("Steckdosenleiste 6-fach", Decimal("14.90")),
            ("Netzwerkkabel Cat 6, 5 m", Decimal("6.80")),
            ("Arbeitszeit Elektriker", Decimal("58.00")),
            ("LED-Panel 60x60", Decimal("42.00")),
        ],
    },
    "legal": {
        "en": [
            ("Contract review", Decimal("240.00")),
            ("Trademark search", Decimal("180.00")),
            ("Advice call, per hour", Decimal("260.00")),
        ],
    },
    "design": {
        "fr": [
            ("Direction artistique, jour", Decimal("650.00")),
            ("Retouche photo", Decimal("45.00")),
            ("Maquette web, page", Decimal("380.00")),
            ("Licence typographique", Decimal("120.00")),
        ],
    },
}

MERCHANTS = [
    ("Corner Bean Coffee", "GBP", "en", Decimal(20)),
    ("Bäckerei Sonnenkorn", "EUR", "de", Decimal(7)),
    ("Café des Arts", "EUR", "fr", Decimal(10)),
    ("Station Taxi Co", "GBP", "en", Decimal(20)),
]
MERCHANT_ITEMS = {
    "en": [
        ("Flat white", Decimal("3.40")),
        ("Croissant", Decimal("2.60")),
        ("Sparkling water", Decimal("1.90")),
        ("Taxi fare", Decimal("14.80")),
        ("Sandwich", Decimal("5.50")),
    ],
    "de": [
        ("Laugenbrezel", Decimal("1.20")),
        ("Kaffee groß", Decimal("3.10")),
        ("Käsebrötchen", Decimal("2.90")),
        ("Apfelschorle", Decimal("2.40")),
    ],
    "fr": [
        ("Café crème", Decimal("3.20")),
        ("Croque-monsieur", Decimal("7.50")),
        ("Jus d'orange", Decimal("4.00")),
        ("Tarte du jour", Decimal("5.20")),
    ],
}
