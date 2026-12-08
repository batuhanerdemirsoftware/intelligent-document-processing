from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from tests.integration.conftest import ACCT_TOKEN

AUTH = {"Authorization": f"Bearer {ACCT_TOKEN}"}


def bill(**kw: Any) -> dict[str, Any]:
    return {
        "external_ref": "doc_1",
        "supplier_id": "SUP-002",
        "supplier_name": "Kessler Druck GmbH",
        "invoice_number": "F2026-1",
        "issue_date": "2026-07-05",
        "currency": "EUR",
        "net_amount": "100.00",
        "tax_amount": "19.00",
        "gross_amount": "119.00",
        "lines": [{"description": "Flyer", "quantity": "1", "unit_price": "100", "amount": "100"}],
    } | kw


def post(c: TestClient, body: dict[str, Any], key: str = "doc_1-key") -> Any:
    return c.post("/api/v1/bills", json=body, headers=AUTH | {"Idempotency-Key": key})


def test_book_then_replay(accounting: TestClient) -> None:
    first = post(accounting, bill())
    again = post(accounting, bill())
    assert first.status_code == 201 and again.status_code == 200
    assert again.headers["Idempotent-Replayed"] == "true"
    assert first.json()["id"] == again.json()["id"] == "BILL-00001"
    listed = accounting.get("/api/v1/bills", headers=AUTH).json()["results"]
    assert len(listed) == 1


def test_key_reuse_with_another_body_is_refused(accounting: TestClient) -> None:
    post(accounting, bill())
    r = post(accounting, bill(invoice_number="F2026-2"))
    assert r.status_code == 409 and "different body" in r.json()["detail"]


def test_same_invoice_under_a_new_key_is_a_duplicate(accounting: TestClient) -> None:
    post(accounting, bill())
    r = post(accounting, bill(external_ref="doc_2"), key="doc_2-key")
    assert r.status_code == 409 and "already booked" in r.json()["detail"]


def test_validation(accounting: TestClient) -> None:
    assert post(accounting, bill(supplier_id="SUP-999")).status_code == 422
    assert post(accounting, bill(supplier_id=None)).status_code == 422
    assert post(accounting, bill(gross_amount="120.00")).status_code == 422
    assert post(accounting, bill(net_amount="90.00", gross_amount="109.00")).status_code == 422
    short = accounting.post("/api/v1/bills", json=bill(), headers=AUTH | {"Idempotency-Key": "x"})
    assert short.status_code == 422


def test_auth_faults_health_and_ledger(accounting: TestClient) -> None:
    assert (
        accounting.post(
            "/api/v1/bills", json=bill(), headers={"Idempotency-Key": "k" * 10}
        ).status_code
        == 401
    )
    assert (
        accounting.post(
            "/__admin/faults", json={"count": 1, "status": 503}, headers=AUTH
        ).status_code
        == 200
    )
    assert post(accounting, bill()).status_code == 503
    assert post(accounting, bill()).status_code == 201
    assert accounting.get("/health").json() == {"status": "ok", "database": "ok"}
    page = accounting.get("/")
    assert "BILL-00001" in page.text and "Kessler Druck GmbH" in page.text
