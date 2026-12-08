"""The structured data each document type is turned into (also the generator's ground truth)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

DocType = Literal["invoice", "receipt", "contract"]
CLAUSES = (
    "confidentiality",
    "limitation_of_liability",
    "termination_for_convenience",
    "data_protection",
    "non_solicitation",
)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LineItem(_Strict):
    """One invoice or receipt line."""

    description: str = Field(min_length=1, max_length=200)
    quantity: Decimal
    unit_price: Decimal
    amount: Decimal


class InvoiceData(_Strict):
    """An incoming supplier invoice."""

    invoice_number: str = Field(min_length=1, max_length=40)
    supplier_name: str = Field(min_length=1, max_length=120)
    supplier_vat_id: str | None = None
    issue_date: date
    due_date: date | None = None
    currency: Literal["EUR", "GBP", "USD"]
    line_items: list[LineItem] = Field(default_factory=list, max_length=200)
    subtotal: Decimal
    tax_rate: Decimal | None = None
    tax_amount: Decimal
    total: Decimal


class ReceiptData(_Strict):
    """A till receipt (expenses)."""

    merchant_name: str = Field(min_length=1, max_length=120)
    receipt_date: date
    currency: Literal["EUR", "GBP", "USD"]
    line_items: list[LineItem] = Field(default_factory=list, max_length=200)
    tax_amount: Decimal | None = None
    total: Decimal
    payment_method: Literal["card", "cash"] | None = None


class ContractData(_Strict):
    """Key terms of a supplier contract."""

    title: str = Field(min_length=1, max_length=200)
    party_a: str = Field(min_length=1, max_length=120)
    party_b: str = Field(min_length=1, max_length=120)
    effective_date: date
    end_date: date | None = None
    auto_renewal: bool
    renewal_period_months: int | None = Field(default=None, ge=1, le=120)
    notice_period_days: int | None = Field(default=None, ge=0, le=730)
    governing_law: str | None = None
    liability_cap: Decimal | None = None
    payment_terms_days: int | None = Field(default=None, ge=0, le=365)
    clauses: list[str] = Field(default_factory=list)
