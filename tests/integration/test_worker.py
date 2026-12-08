from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from idp.db.store import Store
from idp.documents.reader import check
from idp.export.accounting import AccountingClient
from idp.export.errors import ExportError, PermanentExportError
from idp.export.sheets import FileSheets
from idp.llm.mock import MockProvider
from idp.validation.suppliers import SupplierMaster
from idp.worker import Worker, sheets_backend
from tests.conftest import file_bytes
from tests.integration.conftest import ACCT_TOKEN, settings


class Sheets:
    name = "fake"

    def __init__(self, *errors: Exception) -> None:
        self.errors = list(errors)
        self.rows: list[list[str]] = []

    def append(self, doc_type: str, row: list[str]) -> str:
        if self.errors:
            raise self.errors.pop(0)
        self.rows.append(row)
        return f"sheet#{row[0]}"


def make(
    store: Store,
    master: SupplierMaster,
    accounting: TestClient | None = None,
    sheets: Any = None,
    **kw: Any,
) -> Worker:
    transport = (
        accounting._transport
        if accounting
        else httpx.MockTransport(lambda r: httpx.Response(201, json={"id": "BILL-X"}))
    )
    client = AccountingClient("http://testserver", ACCT_TOKEN, httpx.Client(transport=transport))
    return Worker(store, settings(**kw), master, MockProvider(), client, sheets or Sheets())


def test_auto_approved_invoice_is_booked_and_written(
    store: Store,
    master: SupplierMaster,
    accounting: TestClient,
    corpus: Path,
    manifest: dict[str, Any],
    tmp_path: Path,
) -> None:
    doc_id, _ = store.add(check(file_bytes(corpus, manifest, "inv-01")), "inv-01.pdf", "t")
    w = make(store, master, accounting, FileSheets(tmp_path))
    assert w.process_one()
    assert store.get(doc_id)["status"] == "auto_approved"
    while w.export_one():
        pass
    assert store.get(doc_id)["status"] == "exported"
    assert {e["external_id"] for e in store.exports_of(doc_id)} == {
        "BILL-00001",
        f"invoices.csv#{doc_id}",
    }
    assert (tmp_path / "documents.xlsx").exists()
    assert not w.process_one() and not w.export_one()


def test_duplicate_upload_is_flagged_by_the_worker(
    store: Store, master: SupplierMaster, corpus: Path, manifest: dict[str, Any]
) -> None:
    first, _ = store.add(check(file_bytes(corpus, manifest, "inv-04")), "inv-04.pdf", "t")
    second, _ = store.add(check(file_bytes(corpus, manifest, "inv-45")), "inv-45.pdf", "t")
    w = make(store, master)
    w.process_one()
    w.process_one()
    doc = store.get(second)
    assert doc["status"] == "needs_review" and doc["duplicate_of"] == first


def test_unreadable_file_fails_permanently(store: Store, master: SupplierMaster) -> None:
    doc_id, _ = store.add(check(b"%PDF-1.4 not really a pdf"), "bad.pdf", "t")
    make(store, master).process_one()
    doc = store.get(doc_id)
    assert doc["status"] == "failed" and "unreadable" in doc["last_error"]


def test_crash_is_retried_with_backoff(
    store: Store,
    master: SupplierMaster,
    corpus: Path,
    manifest: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    doc_id, _ = store.add(check(file_bytes(corpus, manifest, "inv-02")), "inv-02.pdf", "t")
    w = make(store, master)

    def boom(*a: Any, **k: Any) -> Any:
        raise RuntimeError("tesseract crashed")

    monkeypatch.setattr("idp.worker.process", boom)
    w.process_one()
    doc = store.get(doc_id)
    assert doc["status"] == "queued" and doc["attempts"] == 1
    assert "tesseract crashed" in doc["last_error"]


def test_llm_budget_is_respected(
    store: Store, master: SupplierMaster, corpus: Path, manifest: dict[str, Any]
) -> None:
    from idp.llm.extract import LlmCall

    store.record_llm("x", LlmCall("mock", "m", [], 1000, 0, True))
    doc_id, _ = store.add(check(file_bytes(corpus, manifest, "inv-39")), "inv-39.pdf", "t")
    w = make(store, master, llm_daily_token_budget=500)
    assert not w.llm_allowed()
    w.process_one()
    assert store.tokens_today() == 1000  # no new call
    assert store.get(doc_id)["status"] == "needs_review"


def test_export_errors_retry_then_park(
    store: Store, master: SupplierMaster, corpus: Path, manifest: dict[str, Any]
) -> None:
    doc_id, _ = store.add(check(file_bytes(corpus, manifest, "rcp-01")), "rcp-01.pdf", "t")
    sheets = Sheets(ExportError("timeout"), PermanentExportError("403"))
    w = make(store, master, sheets=sheets, retry_base_seconds=1)
    w.process_one()
    w.export_one()
    job = store.exports_of(doc_id)[0]
    assert job["status"] == "pending" and job["last_error"] == "timeout"
    with store.engine.begin() as conn:  # skip the backoff wait
        from sqlalchemy import text

        conn.execute(text("UPDATE idp.exports SET next_attempt_at = now()"))
    w.export_one()
    assert store.exports_of(doc_id)[0]["status"] == "dead"


def test_unknown_vendor_is_parked_not_retried(
    store: Store,
    master: SupplierMaster,
    accounting: TestClient,
    corpus: Path,
    manifest: dict[str, Any],
) -> None:
    doc_id, _ = store.add(check(file_bytes(corpus, manifest, "inv-25")), "inv-25.pdf", "t")
    w = make(store, master, accounting)
    w.process_one()
    doc = store.get(doc_id)
    assert store.decide(doc_id, True, "rev", doc["data"], "known supplier, new to us")
    while w.export_one():
        pass
    acct = next(e for e in store.exports_of(doc_id) if e["target"] == "accounting")
    assert acct["status"] == "dead" and "unknown vendor" in acct["last_error"]


def test_sheets_backend_choice(tmp_path: Path) -> None:
    assert sheets_backend(settings(export_dir=tmp_path)).name == "file"
    with pytest.raises(ValueError, match="GOOGLE_SERVICE_ACCOUNT_FILE"):
        sheets_backend(settings(sheet_backend="google", google_service_account_file=None))


def test_run_loop_stops_on_signal(
    store: Store, master: SupplierMaster, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = make(store, master, worker_poll_seconds=0.01)
    calls = {"n": 0}

    def tick() -> bool:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("database restarting")
        w.stopping = calls["n"] >= 3
        return False

    monkeypatch.setattr(w, "process_one", tick)
    monkeypatch.setattr(w, "export_one", lambda: False)
    monkeypatch.setattr("idp.worker.time.sleep", lambda s: None)
    monkeypatch.setattr("idp.worker.signal.signal", lambda *a: None)
    w.run()
    assert calls["n"] == 3
