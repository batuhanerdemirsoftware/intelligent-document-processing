from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine

from idp.db.store import Store
from idp.documents.reader import check
from idp.llm.mock import MockProvider
from idp.validation.suppliers import SupplierMaster
from idp.web import app as web
from idp.worker import Worker
from tests.conftest import file_bytes
from tests.integration.conftest import API_TOKEN, login, settings
from tests.integration.test_worker import Sheets

Reviewer = tuple[TestClient, str]


def processed(store: Store, master: SupplierMaster, data: bytes, name: str) -> str:
    """Store a file and run the worker over it (no exports)."""
    doc_id, _ = store.add(check(data), name, "test")
    w = Worker(store, settings(), master, MockProvider(), None, Sheets())  # type: ignore[arg-type]
    while w.process_one():
        pass
    return doc_id


@pytest.fixture
def inv27(store: Store, master: SupplierMaster, corpus: Path, manifest: dict[str, Any]) -> str:
    return processed(store, master, file_bytes(corpus, manifest, "inv-27"), "inv-27.pdf")


def test_pages_need_login(client: TestClient) -> None:
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert client.get("/ui/status.json").status_code == 401
    assert client.get("/documents/x/pages/1.png").status_code == 401


def test_login_csrf_and_throttle(client: TestClient) -> None:
    assert (
        client.post(
            "/login", data={"username": "reviewer", "password": "x", "csrf": "forged"}
        ).status_code
        == 403
    )
    for _ in range(5):
        login(client, password="wrong")
    page = client.get("/login")
    csrf = page.text.split('name="csrf" value="')[1].split('"')[0]
    blocked = client.post(
        "/login", data={"username": "reviewer", "password": "test-reviewer-pw", "csrf": csrf}
    )
    assert blocked.status_code == 401 and "Too many attempts" in blocked.text


def test_empty_queue_and_security_headers(reviewer: Reviewer) -> None:
    c, _ = reviewer
    r = c.get("/")
    assert "Nothing to check." in r.text
    assert "script-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY"
    assert "No failed documents" in c.get("/?tab=failed").text
    assert "No documents yet" in c.get("/?tab=all").text
    assert "Nothing to check." in c.get("/?tab=bogus").text  # unknown tab: the default


def test_upload_dedupes_and_refuses_bad_files(
    reviewer: Reviewer, corpus: Path, manifest: dict[str, Any]
) -> None:
    c, csrf = reviewer
    pdf = file_bytes(corpus, manifest, "inv-01")
    files = [
        ("files", ("inv-01.pdf", pdf, "application/pdf")),
        ("files", ("again.pdf", pdf, "application/pdf")),
        ("files", ("evil.exe", b"MZ\x90\x00", "application/pdf")),
    ]
    r = c.post("/upload", data={"csrf": csrf}, files=files)
    assert "1 document added" in r.text
    assert "had been uploaded before" in r.text
    assert "evil.exe: unsupported file type" in r.text
    assert "Reading" in r.text and 'data-poll="/ui/status.json"' in r.text
    assert c.get("/ui/status.json").json()["reading"] == 1
    assert c.post("/upload", data={"csrf": "x"}, files=files[:1]).status_code == 403


def test_review_page_shows_issue_and_highlight_boxes(reviewer: Reviewer, inv27: str) -> None:
    c, _ = reviewer
    r = c.get(f"/documents/{inv27}")
    assert "9 × 129.00 ≠ 1171.00" in r.text
    assert '<rect class="hl' in r.text and 'data-field="items.0"' in r.text
    assert "Approve anyway" in r.text
    png = c.get(f"/documents/{inv27}/pages/1.png")
    assert png.headers["content-type"] == "image/png" and png.content[:4] == b"\x89PNG"
    assert c.get(f"/documents/{inv27}/pages/1.png").content == png.content  # cached
    assert c.get(f"/documents/{inv27}/pages/9.png").status_code == 404
    orig = c.get(f"/documents/{inv27}/original")
    assert orig.content[:5] == b"%PDF-" and "attachment" in orig.headers["content-disposition"]
    assert c.get("/documents/nope", headers={"accept": "text/html"}).status_code == 404


def test_edit_field_reruns_checks_and_keeps_history(reviewer: Reviewer, inv27: str) -> None:
    c, csrf = reviewer
    r = c.post(
        f"/documents/{inv27}/fields",
        data={"csrf": csrf, "name": "items.0.amount", "value": "1161,00"},
    )
    assert "Saved items 0 amount. Checks ran again." in r.text
    assert "9 × 129.00" not in r.text
    assert "Line items add up to 1161.00, the subtotal says 1171.00." in r.text
    bad = c.post(
        f"/documents/{inv27}/fields", data={"csrf": csrf, "name": "issue_date", "value": "someday"}
    )
    assert "not a valid issue date" in bad.text
    assert "Edit history (1)" in bad.text


def test_approve_needs_override_and_reason_when_problems_remain(
    reviewer: Reviewer, inv27: str, store: Store
) -> None:
    c, csrf = reviewer
    url = f"/documents/{inv27}/decision"
    r = c.post(url, data={"csrf": csrf, "action": "approve"})
    assert "There are open problems" in r.text
    r = c.post(url, data={"csrf": csrf, "action": "approve", "override": "true"})
    assert "Say why" in r.text
    r = c.post(
        url,
        data={
            "csrf": csrf,
            "action": "approve",
            "override": "true",
            "note": "supplier confirmed by phone",
        },
    )
    assert store.get(inv27)["status"] == "approved"
    assert {e["target"] for e in store.exports_of(inv27)} == {"accounting", "sheet"}
    again = c.post(url, data={"csrf": csrf, "action": "reject"})
    assert "already decided" in again.text
    edit = c.post(f"/documents/{inv27}/fields", data={"csrf": csrf, "name": "total", "value": "1"})
    assert "no longer under review" in edit.text


def test_reject_moves_to_the_next_document(
    reviewer: Reviewer,
    store: Store,
    master: SupplierMaster,
    corpus: Path,
    manifest: dict[str, Any],
) -> None:
    c, csrf = reviewer
    a = processed(store, master, file_bytes(corpus, manifest, "inv-25"), "inv-25.pdf")
    b = processed(store, master, file_bytes(corpus, manifest, "inv-27"), "inv-27.pdf")
    r = c.post(
        f"/documents/{a}/decision", data={"csrf": csrf, "action": "reject"}, follow_redirects=False
    )
    assert r.headers["location"] == f"/documents/{b}"
    assert store.get(a)["status"] == "rejected"


def test_approve_blocked_without_required_fields(
    reviewer: Reviewer,
    store: Store,
    master: SupplierMaster,
    corpus: Path,
    manifest: dict[str, Any],
) -> None:
    c, csrf = reviewer
    doc_id, _ = store.add(check(file_bytes(corpus, manifest, "inv-39")), "inv-39.pdf", "t")
    w = Worker(store, settings(llm_provider="none"), master, None, None, Sheets())  # type: ignore[arg-type]
    w.process_one()
    assert store.get(doc_id)["data"] is None
    r = c.post(
        f"/documents/{doc_id}/decision",
        data={"csrf": csrf, "action": "approve", "override": "true", "note": "x"},
    )
    assert "Fill in the required fields" in r.text


def test_failed_document_can_be_retried(
    reviewer: Reviewer, store: Store, master: SupplierMaster
) -> None:
    c, csrf = reviewer
    doc_id = processed(store, master, b"%PDF-1.4 broken", "broken.pdf")
    page = c.get("/?tab=failed")
    assert "broken.pdf" in page.text and "unreadable" in page.text
    assert "Could not read this file" in c.get(f"/documents/{doc_id}").text
    r = c.post(f"/documents/{doc_id}/retry", data={"csrf": csrf})
    assert "Queued again" in r.text
    r = c.post(f"/documents/{doc_id}/retry", data={"csrf": csrf})
    assert "Only failed documents" in r.text


def test_dead_exports_page_and_retry(reviewer: Reviewer, store: Store) -> None:
    c, csrf = reviewer
    assert "Every export went through" in c.get("/exports").text
    doc_id, _ = store.add(check(b"%PDF-1.4 e"), "e.pdf", "t")
    store.save_result(
        doc_id,
        {
            "status": "auto_approved",
            "doc_type": "receipt",
            "data": {},
            "extraction": {"fields": {}},
            "reasons": [],
        },
    )
    job = store.claim_export()
    store.export_failed(job["id"], "HTTP 403", 1, 1)
    page = c.get("/exports")
    assert "HTTP 403" in page.text
    assert "Export queued again" in c.post(f"/exports/{job['id']}/retry", data={"csrf": csrf}).text
    assert "not waiting" in c.post(f"/exports/{job['id']}/retry", data={"csrf": csrf}).text


def test_api_upload_is_idempotent(
    client: TestClient, corpus: Path, manifest: dict[str, Any]
) -> None:
    pdf = file_bytes(corpus, manifest, "inv-02")
    auth = {"Authorization": f"Bearer {API_TOKEN}"}
    assert client.post("/api/v1/documents", files={"file": ("a.pdf", pdf)}).status_code == 401
    first = client.post("/api/v1/documents", files={"file": ("a.pdf", pdf)}, headers=auth)
    second = client.post("/api/v1/documents", files={"file": ("b.pdf", pdf)}, headers=auth)
    assert first.status_code == 202 and second.status_code == 200
    assert first.json()["id"] == second.json()["id"]
    bad = client.post("/api/v1/documents", files={"file": ("x", b"hello")}, headers=auth)
    assert bad.status_code == 422
    got = client.get(f"/api/v1/documents/{first.json()['id']}", headers=auth).json()
    assert got["status"] == "queued" and got["data"] is None
    assert client.get("/api/v1/documents/nope", headers=auth).status_code == 404


def test_body_limit_and_health(client: TestClient, store: Store) -> None:
    r = client.post(
        "/login",
        content=b"x" * 300_000,
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert r.status_code == 413
    assert client.get("/health").json()["database"] == "ok"
    broken = web.create_app(
        settings(), Store(create_engine("postgresql+psycopg://idp_app:wrong@127.0.0.1:1/idp"))
    )
    with TestClient(broken) as c:
        assert c.get("/health").status_code == 503


def test_app_refuses_to_start_without_session_secret(store: Store) -> None:
    with pytest.raises(RuntimeError, match="SESSION_SECRET"):
        web.create_app(settings(session_secret=SecretStr("")), store)


def test_logout(reviewer: Reviewer) -> None:
    c, csrf = reviewer
    c.post("/logout", data={"csrf": csrf})
    assert c.get("/", follow_redirects=False).status_code == 303
