from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import ProgrammingError

from idp.db.store import Store
from idp.documents.reader import check
from idp.llm.extract import LlmCall
from tests.conftest import file_bytes


def _add(store: Store, data: bytes, name: str = "a.pdf") -> str:
    doc_id, _ = store.add(check(data), name, "test")
    return doc_id


def _result(status: str = "needs_review", doc_type: str = "invoice", **kw: Any) -> dict[str, Any]:
    return {
        "status": status,
        "doc_type": doc_type,
        "language": "en",
        "pages": 1,
        "ocr": "no",
        "extraction": {"doc_type": doc_type, "fields": {}, "items": [], "issues": []},
        "data": {"invoice_number": "1"},
        "reasons": [],
        **kw,
    }


def test_same_file_is_stored_once(store: Store, corpus: Path, manifest: dict[str, Any]) -> None:
    data = file_bytes(corpus, manifest, "inv-01")
    first, new1 = store.add(check(data), "a.pdf", "test")
    second, new2 = store.add(check(data), "copy.pdf", "test")
    assert (first, new1, new2) == (second, True, False)


def test_claim_is_exclusive_across_threads(
    store: Store, corpus: Path, manifest: dict[str, Any]
) -> None:
    ids = {_add(store, file_bytes(corpus, manifest, k)) for k in ("inv-01", "inv-02", "inv-04")}
    claimed: list[str] = []
    lock = threading.Lock()

    def worker() -> None:
        while (c := store.claim()) is not None:
            with lock:
                claimed.append(c[0])

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(claimed) == sorted(ids)  # every document once, none twice


def test_failures_back_off_then_give_up(store: Store, owner_engine: Engine) -> None:
    doc_id = _add(store, b"%PDF-1.4 x")
    store.claim()
    assert store.fail(doc_id, "boom", max_attempts=2, base_seconds=30) == "queued"
    assert store.claim() is None  # backing off
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE idp.documents SET next_attempt_at = now()"))
    store.claim()
    assert store.fail(doc_id, "boom", max_attempts=2, base_seconds=30) == "failed"
    assert store.retry(doc_id, "reviewer")
    assert not store.retry(doc_id, "reviewer")  # only failed documents
    assert store.get(doc_id)["status"] == "queued"


def test_stale_processing_rows_are_taken_back(store: Store, owner_engine: Engine) -> None:
    doc_id = _add(store, b"%PDF-1.4 y")
    store.claim()
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE idp.documents SET updated_at = now() - interval '1 hour'"))
    again = store.claim()
    assert again is not None and again[0] == doc_id


def test_outbox_lifecycle(store: Store) -> None:
    doc_id = _add(store, b"%PDF-1.4 z")
    store.save_result(doc_id, _result("auto_approved"))
    first = store.claim_export()
    second = store.claim_export()
    assert {first["target"], second["target"]} == {"accounting", "sheet"}
    assert store.claim_export() is None  # both leased
    store.export_done(first["id"], "BILL-1")
    assert store.export_failed(second["id"], "503", max_attempts=1, base_seconds=1) == "dead"
    assert store.get(doc_id)["status"] == "auto_approved"
    assert [e["id"] for e in store.dead_exports()] == [second["id"]]
    assert store.retry_export(second["id"], "reviewer")
    again = store.claim_export()
    store.export_done(again["id"], "invoices.csv#x")
    assert store.get(doc_id)["status"] == "exported"
    assert store.counts()["dead_exports"] == 0


def test_transient_export_failure_is_retried_later(store: Store) -> None:
    doc_id = _add(store, b"%PDF-1.4 r")
    store.save_result(doc_id, _result("auto_approved", doc_type="receipt"))
    job = store.claim_export()
    assert store.export_failed(job["id"], "timeout", max_attempts=5, base_seconds=60) == "pending"
    assert store.claim_export() is None


def test_decide_once_and_edit_only_under_review(store: Store) -> None:
    doc_id = _add(store, b"%PDF-1.4 d")
    store.save_result(doc_id, _result())
    ext = {"doc_type": "invoice", "fields": {"invoice_number": {"value": "7"}}}
    assert store.save_edit(doc_id, ext, "invoice_number", "1", "7", 0.4, "rev", [], None)
    assert store.get(doc_id)["invoice_number"] == "7"
    assert store.decide(doc_id, True, "rev", {"x": 1})
    assert not store.decide(doc_id, False, "rev", None)
    assert not store.save_edit(doc_id, ext, "invoice_number", "7", "8", 1, "rev", [], None)
    assert len(store.edits(doc_id)) == 1
    assert {e["target"] for e in store.exports_of(doc_id)} == {"accounting", "sheet"}


def test_duplicate_lookup_ignores_rejected(store: Store) -> None:
    a = _add(store, b"%PDF-1.4 a")
    b = _add(store, b"%PDF-1.4 b")
    store.save_result(a, _result(supplier_name="Kessler Druck GmbH", invoice_number="F1"))
    key = {"supplier_name": "kessler druck gmbh", "invoice_number": "F1"}
    assert store.duplicate_of(b, key) == a
    assert store.duplicate_of(a, key) is None
    assert store.duplicate_of(b, {"supplier_name": None, "invoice_number": "F1"}) is None
    store.decide(a, False, "rev", None)
    assert store.duplicate_of(b, key) is None


def test_llm_budget_counts_today(store: Store) -> None:
    store.record_llm("d", LlmCall("mock", "m", ["total"], 100, 20, True))
    store.record_llm("d", LlmCall("mock", "m", ["total"], 5, 0, False, "boom"))
    assert store.tokens_today() == 125


@pytest.mark.parametrize(
    "statement",
    [
        "DELETE FROM idp.documents",
        "UPDATE idp.audit_log SET actor = 'x'",
        "DELETE FROM idp.llm_calls",
        "UPDATE idp.field_edits SET actor = 'x'",
        "DROP TABLE idp.exports",
        "ALTER TABLE idp.documents ADD COLUMN x int",
        "CREATE TABLE idp.evil (id int)",
        "SELECT * FROM acct.bills",
    ],
)
def test_app_role_is_least_privilege(store: Store, app_engine: Engine, statement: str) -> None:
    with pytest.raises(ProgrammingError), app_engine.begin() as conn:
        conn.execute(text(statement))
