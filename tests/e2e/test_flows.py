from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from tests.e2e.conftest import wait_for

pytestmark = pytest.mark.e2e


def upload(api: httpx.Client, path: Path) -> str:
    r = api.post("/api/v1/documents", files={"file": (path.name, path.read_bytes())})
    assert r.status_code in (200, 202), r.text
    return str(r.json()["id"])


def settled(api: httpx.Client, doc_id: str, states: tuple[str, ...]) -> dict[str, Any]:
    def probe() -> dict[str, Any] | None:
        doc = api.get(f"/api/v1/documents/{doc_id}").json()
        return doc if doc["status"] in states else None

    return wait_for(probe)


def manifest(folder: Path) -> dict[str, dict[str, Any]]:
    return {i["doc_id"]: i for i in json.loads((folder / "manifest.json").read_text())}


def test_clean_invoice_is_booked_without_a_person(
    api: httpx.Client, ledger: httpx.Client, fresh: Path
) -> None:
    m = manifest(fresh)
    doc_id = upload(api, fresh / m["inv-01"]["file"])
    doc = settled(api, doc_id, ("exported",))
    assert doc["data"]["invoice_number"] == m["inv-01"]["truth"]["invoice_number"]
    bills = ledger.get("/api/v1/bills").json()["results"]
    assert any(b["external_ref"] == doc_id for b in bills)


def test_same_file_twice_is_one_document(api: httpx.Client, fresh: Path) -> None:
    m = manifest(fresh)
    first = upload(api, fresh / m["inv-02"]["file"])
    assert upload(api, fresh / m["inv-02"]["file"]) == first


def test_reviewer_fixes_a_scan_and_approves(
    api: httpx.Client, ledger: httpx.Client, browser: httpx.Client, fresh: Path
) -> None:
    m = manifest(fresh)
    doc_id = upload(api, fresh / m["inv-29"]["file"])
    doc = settled(api, doc_id, ("needs_review", "exported"))
    if doc["status"] == "needs_review":
        csrf = browser.headers["x-csrf"]
        truth = m["inv-29"]["truth"]
        r = browser.post(
            f"/documents/{doc_id}/fields",
            data={"csrf": csrf, "name": "invoice_number", "value": truth["invoice_number"]},
        )
        assert "Checks ran again" in r.text
        r = browser.post(
            f"/documents/{doc_id}/decision",
            data={
                "csrf": csrf,
                "action": "approve",
                "override": "true",
                "note": "checked against the paper copy",
            },
        )
        assert r.status_code == 200
    settled(api, doc_id, ("exported",))
    assert any(b["external_ref"] == doc_id for b in ledger.get("/api/v1/bills").json()["results"])


def test_accounting_outage_is_retried(api: httpx.Client, ledger: httpx.Client, fresh: Path) -> None:
    r = ledger.post("/__admin/faults", json={"count": 2, "status": 503})
    if r.status_code == 404:
        pytest.skip("ACCOUNTING_FAULT_INJECTION is off")
    m = manifest(fresh)
    doc_id = upload(api, fresh / m["rcp-01"]["file"])  # receipts go to the sheet only
    settled(api, doc_id, ("exported",))
    doc_id = upload(api, fresh / m["inv-02"]["file"])
    doc = settled(api, doc_id, ("exported",))
    acct = next(e for e in doc["exports"] if e["target"] == "accounting")
    assert acct["external_id"].startswith("BILL-")


def test_rejected_upload_and_bad_token(api: httpx.Client) -> None:
    r = api.post("/api/v1/documents", files={"file": ("x.exe", b"MZ\x90\x00")})
    assert r.status_code == 422
    r = httpx.post(
        f"{api.base_url}/api/v1/documents",
        files={"file": ("a.pdf", b"%PDF-")},
        headers={"Authorization": "Bearer wrong"},
    )
    assert r.status_code == 401


def test_health(api: httpx.Client, ledger: httpx.Client) -> None:
    assert api.get("/health").json()["status"] == "ok"
    assert ledger.get("/health").json()["status"] == "ok"
