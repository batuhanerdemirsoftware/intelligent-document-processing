from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from idp.documents.model import Document
from idp.pipeline import process, revalidate
from idp.review import EditError, apply_edit, from_json, parse_input
from idp.validation.suppliers import SupplierMaster
from tests.conftest import BUYER


@pytest.mark.parametrize(
    ("name", "text", "value"),
    [
        ("issue_date", "05.07.2026", date(2026, 7, 5)),
        ("issue_date", "2026-07-05", date(2026, 7, 5)),
        ("total", "1.393,49", Decimal("1393.49")),
        ("notice_period_days", "90", 90),
        ("auto_renewal", "yes", True),
        ("auto_renewal", "false", False),
        (
            "clauses",
            "confidentiality, data_protection, confidentiality",
            ["confidentiality", "data_protection"],
        ),
        ("currency", "gbp", "GBP"),
        ("payment_method", "Card", "card"),
        ("invoice_number", " INV-1 ", "INV-1"),
        ("quantity", "2,5", Decimal("2.5")),
        ("total", "", None),
    ],
)
def test_parse_input(name: str, text: str, value: Any) -> None:
    assert parse_input(name, text) == value


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("issue_date", "someday"),
        ("total", "lots"),
        ("notice_period_days", "ninety"),
        ("auto_renewal", "maybe"),
        ("currency", "JPY"),
        ("payment_method", "barter"),
    ],
)
def test_parse_input_rejects(name: str, text: str) -> None:
    with pytest.raises(EditError):
        parse_input(name, text)


def test_json_round_trip_and_edit_fixes_the_line(
    docs: dict[str, Document], master: SupplierMaster
) -> None:
    out = process(docs["inv-27"], master=master, buyer_name=BUYER)
    assert out.data is not None and out.decision == "needs_review"
    ex = from_json(out.extraction.to_json())
    assert ex.to_json() == out.extraction.to_json()
    codes = {i.code for i in ex.issues}
    assert "line_mismatch" in codes
    # the planted error: 9 x 129.00 is 1161.00, the invoice prints 1171.00 (and sums it)
    old, new, _conf = apply_edit(ex, "items.0.amount", "1161.00")
    assert (old, new) == (Decimal("1171.00"), Decimal("1161.00"))
    _data, decision, _reasons = revalidate(ex, master=master)
    codes = {i.code for i in ex.issues}
    assert "line_mismatch" not in codes
    assert "lines_vs_subtotal" in codes  # the subtotal still disagrees: a person must decide
    assert decision == "needs_review"
    assert ex.items[0].amount.source == "human"
    assert ex.items[0].amount.confidence == 1.0


def test_editing_the_supplier_matches_the_master_again(
    docs: dict[str, Document], master: SupplierMaster
) -> None:
    out = process(docs["inv-25"], master=master, buyer_name=BUYER)
    ex = from_json(out.extraction.to_json())
    apply_edit(ex, "supplier_name", "Kessler Druck GmbH")
    apply_edit(ex, "supplier_vat_id", "")
    revalidate(ex, master=master)
    assert ex.value("supplier_id").startswith("SUP-")
    assert ex.fields["supplier_vat_id"].source == "master"
    assert not [i for i in ex.issues if i.code == "unknown_supplier"]


def test_duplicate_check_runs_again_after_an_edit(
    docs: dict[str, Document], master: SupplierMaster
) -> None:
    out = process(docs["inv-01"], master=master, buyer_name=BUYER)
    ex = from_json(out.extraction.to_json())
    _, decision, reasons = revalidate(ex, master=master, duplicate_of=lambda key: "doc_x")
    assert decision == "needs_review"
    assert any("doc_x" in r for r in reasons)


def test_edit_guards(docs: dict[str, Document], master: SupplierMaster) -> None:
    out = process(docs["inv-01"], master=master, buyer_name=BUYER)
    ex = from_json(out.extraction.to_json())
    with pytest.raises(EditError, match="cannot be edited"):
        apply_edit(ex, "party_a", "x")
    with pytest.raises(EditError, match="no such line"):
        apply_edit(ex, "items.99.amount", "1")
    with pytest.raises(EditError, match="no such line"):
        apply_edit(ex, "items.0.colour", "1")
    _, new, _ = apply_edit(ex, "items.0.description", "  New text ")
    assert new == "New text"
    _, new_total, _ = apply_edit(ex, "due_date", "")
    assert new_total is None


@pytest.mark.parametrize(
    "name", ["items.0", "items.x.amount", "items.0.amount.extra", "items.-1.amount"]
)
def test_malformed_line_item_names_are_edit_errors(
    docs: dict[str, Document], master: SupplierMaster, name: str
) -> None:
    ex = from_json(process(docs["inv-01"], master=master, buyer_name=BUYER).extraction.to_json())
    with pytest.raises(EditError, match="no such line"):
        apply_edit(ex, name, "1")


@pytest.mark.parametrize("cell", ["description", "quantity", "amount"])
def test_a_line_cell_cannot_be_cleared(
    docs: dict[str, Document], master: SupplierMaster, cell: str
) -> None:
    ex = from_json(process(docs["inv-01"], master=master, buyer_name=BUYER).extraction.to_json())
    with pytest.raises(EditError, match="needs all four cells"):
        apply_edit(ex, f"items.0.{cell}", "  ")


@pytest.mark.parametrize(
    ("name", "text"), [("total", "1000000000000"), ("unit_price", "99 999 999 999,00")]
)
def test_out_of_range_numbers_are_refused(name: str, text: str) -> None:
    with pytest.raises(EditError, match="out of range"):
        parse_input(name, text)


def test_an_invalid_line_becomes_an_issue_not_a_crash(
    docs: dict[str, Document], master: SupplierMaster
) -> None:
    ex = from_json(process(docs["inv-01"], master=master, buyer_name=BUYER).extraction.to_json())
    ex.items[0].description.value = "x" * 300  # longer than the schema allows
    data, decision, _ = revalidate(ex, master=master)
    assert data is None and decision == "needs_review"
    assert any(i.code == "schema" for i in ex.issues)
