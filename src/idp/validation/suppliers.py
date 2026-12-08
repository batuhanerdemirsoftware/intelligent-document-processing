"""Match the extracted supplier against the master list (VAT ID exact, name fuzzy)."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from rapidfuzz import fuzz, process

NAME_THRESHOLD = 88


@dataclass(frozen=True)
class MasterSupplier:
    """One row of the supplier master list."""

    supplier_id: str
    name: str
    vat_id: str
    iban: str
    currency: str


@dataclass(frozen=True)
class Match:
    """Result of a master-list lookup."""

    supplier: MasterSupplier
    by: str  # "vat_id" or "name"
    score: float


class SupplierMaster:
    """The master list, loaded once."""

    def __init__(self, suppliers: list[MasterSupplier]) -> None:
        self.suppliers = suppliers
        self._by_vat = {s.vat_id.upper(): s for s in suppliers}

    @classmethod
    def from_csv(cls, path: Path) -> SupplierMaster:
        """Read the CSV export of the master list."""
        with path.open(encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        return cls(
            [
                MasterSupplier(r["supplier_id"], r["name"], r["vat_id"], r["iban"], r["currency"])
                for r in rows
            ]
        )

    def match(self, name: str | None, vat_id: str | None) -> Match | None:
        """VAT ID first (exact), then the name (token-order-insensitive fuzzy match)."""
        if vat_id and (s := self._by_vat.get(vat_id.upper().replace(" ", ""))):
            return Match(s, "vat_id", 100.0)
        if name:
            names = [s.name for s in self.suppliers]
            best = process.extractOne(name, names, scorer=fuzz.token_sort_ratio)
            if best and best[1] >= NAME_THRESHOLD:
                return Match(self.suppliers[best[2]], "name", float(best[1]))
        return None
