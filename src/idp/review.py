"""Rebuild an extraction from storage and apply a reviewer's edit to one field."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from idp.extraction.parse import parse_amount, parse_date, parse_quantity
from idp.extraction.result import Extraction, Field, Issue, Item

DATES = {"issue_date", "due_date", "receipt_date", "effective_date", "end_date"}
AMOUNTS = {"subtotal", "tax_amount", "total", "tax_rate", "liability_cap", "unit_price", "amount"}
INTS = {"renewal_period_months", "notice_period_days", "payment_terms_days"}
BOOLS = {"auto_renewal"}
LISTS = {"clauses"}
EDITABLE = {
    "invoice": [
        "supplier_name",
        "supplier_vat_id",
        "invoice_number",
        "issue_date",
        "due_date",
        "currency",
        "subtotal",
        "tax_rate",
        "tax_amount",
        "total",
    ],
    "receipt": [
        "merchant_name",
        "receipt_date",
        "currency",
        "total",
        "tax_amount",
        "payment_method",
    ],
    "contract": [
        "title",
        "party_a",
        "party_b",
        "effective_date",
        "end_date",
        "auto_renewal",
        "renewal_period_months",
        "notice_period_days",
        "payment_terms_days",
        "governing_law",
        "liability_cap",
        "clauses",
    ],
}


class EditError(ValueError):
    """The reviewer's input does not fit the field."""


def _typed(name: str, raw: Any) -> Any:
    if raw is None:
        return None
    if name in DATES:
        return date.fromisoformat(str(raw))
    if name in AMOUNTS or name == "quantity":
        return Decimal(str(raw))
    if name in INTS:
        return int(raw)
    if name in BOOLS:
        return raw if isinstance(raw, bool) else str(raw).lower() == "true"
    return raw


def _field(name: str, data: dict[str, Any]) -> Field:
    box = data.get("box")
    return Field(
        _typed(name, data.get("value")),
        float(data["confidence"]),
        data["source"],
        data.get("page"),
        tuple(box) if box else None,
        data.get("raw") or "",
    )


def from_json(data: dict[str, Any]) -> Extraction:
    """Rebuild an Extraction from its to_json() form."""
    ex = Extraction(data["doc_type"], float(data["doc_type_confidence"]), data["language"])
    ex.fields = {k: _field(k, v) for k, v in data["fields"].items()}
    ex.items = [Item(**{k: _field(k, v) for k, v in it.items()}) for it in data["items"]]
    ex.issues = [Issue(**i) for i in data["issues"]]
    return ex


MAX_AMOUNT = 10**10  # far above any real document; keeps totals inside NUMERIC(14, 2)


def parse_input(name: str, text: str) -> Any:
    """Parse what a reviewer typed into the field's type; raise EditError if it does not fit."""
    text = text.strip()
    if text == "":
        return None
    value: Any
    try:
        if name in DATES:
            value = parse_date(text) or date.fromisoformat(text)
        elif name in INTS:
            value = int(text)
        elif name in BOOLS:
            if text.lower() not in ("true", "false", "yes", "no"):
                raise EditError("enter yes or no")
            value = text.lower() in ("true", "yes")
        elif name in LISTS:
            value = sorted({c.strip() for c in text.split(",") if c.strip()})
        elif name == "quantity":
            value = parse_quantity(text)  # at most 5 digits before the decimal mark
        elif name in AMOUNTS:
            value = parse_amount(text)
            if value is not None and abs(value) >= MAX_AMOUNT:
                raise EditError(f"{name.replace('_', ' ')} is out of range")
        elif name == "currency":
            value = text.upper()
            if value not in ("EUR", "GBP", "USD"):
                raise EditError("currency must be EUR, GBP or USD")
        elif name == "payment_method":
            value = text.lower()
            if value not in ("card", "cash"):
                raise EditError("payment method must be card or cash")
        else:
            value = text[:200]
    except EditError:
        raise  # already a message for the reviewer (EditError is a ValueError too)
    except (ValueError, InvalidOperation) as exc:
        raise EditError(f"not a valid {name.replace('_', ' ')}") from exc
    if value is None:
        raise EditError(f"not a valid {name.replace('_', ' ')}")
    return value


def apply_edit(ex: Extraction, name: str, text: str) -> tuple[Any, Any, float]:
    """Set a field (or `items.N.cell`) from reviewer input; returns (old, new, old confidence)."""
    if name.startswith("items."):
        parts = name.split(".")
        cells = ("description", "quantity", "unit_price", "amount")
        if len(parts) != 3 or not parts[1].isdigit() or parts[2] not in cells:
            raise EditError("no such line item cell")
        i, cell = int(parts[1]), parts[2]
        if i >= len(ex.items):
            raise EditError("no such line item cell")
        old = getattr(ex.items[i], cell)
        value = parse_input(cell, text) if cell != "description" else text.strip()[:200]
        if value in (None, ""):
            raise EditError("a line needs all four cells; correct the value instead of clearing it")
        setattr(ex.items[i], cell, Field(value, 1.0, "human", old.page, old.box, old.raw))
        return old.value, value, old.confidence
    if name not in EDITABLE[ex.doc_type]:
        raise EditError("this field cannot be edited")
    previous = ex.fields.get(name)
    value = parse_input(name, text)
    ex.fields[name] = Field(
        value,
        1.0,
        "human",
        previous.page if previous else None,
        previous.box if previous else None,
        previous.raw if previous else "",
    )
    return (previous.value if previous else None), value, (previous.confidence if previous else 0.0)
