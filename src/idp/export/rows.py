"""Flat rows per document type, shared by every spreadsheet backend."""

from __future__ import annotations

from typing import Any

COLUMNS = {
    "invoice": [
        "document_id",
        "supplier_id",
        "supplier_name",
        "invoice_number",
        "issue_date",
        "due_date",
        "currency",
        "subtotal",
        "tax_amount",
        "total",
        "line_items",
        "approved_by",
    ],
    "receipt": [
        "document_id",
        "merchant_name",
        "receipt_date",
        "currency",
        "total",
        "tax_amount",
        "payment_method",
        "approved_by",
    ],
    "contract": [
        "document_id",
        "title",
        "party_a",
        "party_b",
        "effective_date",
        "end_date",
        "auto_renewal",
        "notice_period_days",
        "governing_law",
        "liability_cap",
        "approved_by",
    ],
}
SHEETS = {"invoice": "Invoices", "receipt": "Receipts", "contract": "Contracts"}


def safe_cell(value: Any) -> str:
    """Text for a spreadsheet cell; values that a spreadsheet would run as a formula are quoted."""
    text = "" if value is None else str(value)
    if text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def row(doc_type: str, doc_id: str, data: dict[str, Any], approved_by: str) -> list[str]:
    """One spreadsheet row for an approved document."""
    values = dict(data) | {"document_id": doc_id, "approved_by": approved_by}
    if doc_type == "invoice":
        values["line_items"] = len(data.get("line_items") or [])
    return [safe_cell(values.get(c)) for c in COLUMNS[doc_type]]
