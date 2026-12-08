"""Failure paths found by the independent review: each one ends in a visible state, never a loop."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, text

from idp.db.store import STALE_ERROR, Store
from idp.db.tables import audit_log, metadata
from idp.documents.reader import check
from idp.validation.suppliers import SupplierMaster
from tests.conftest import file_bytes
from tests.integration.conftest import API_TOKEN, csrf_of
from tests.integration.test_accounting_mock import bill, post
from tests.integration.test_store_and_roles import _add, _result
from tests.integration.test_worker import Sheets, make


def _age(owner_engine: Engine, table: str) -> None:
    column = "updated_at" if table == "documents" else "next_attempt_at"
    with owner_engine.begin() as conn:
        conn.execute(text(f"UPDATE idp.{table} SET {column} = now() - interval '1 hour'"))


def test_a_document_that_keeps_killing_the_worker_ends_failed(
    store: Store, owner_engine: Engine
) -> None:
    doc_id = _add(store, b"%PDF-1.4 poison")
    for _ in range(2):  # the worker dies twice while processing it
        assert store.claim(max_attempts=2) is not None
        _age(owner_engine, "documents")
    assert store.claim(max_attempts=2) is None
    doc = store.get(doc_id)
    assert doc["status"] == "failed" and doc["last_error"] == STALE_ERROR
    with store.engine.connect() as conn:
        actions = conn.execute(select(audit_log.c.action)).scalars().all()
    assert "document.failed" in actions


def test_an_export_whose_worker_died_is_parked_after_its_attempts(
    store: Store, owner_engine: Engine
) -> None:
    doc_id = _add(store, b"%PDF-1.4 lease")
    store.save_result(doc_id, _result("auto_approved", doc_type="receipt"))
    assert store.claim_export(max_attempts=1) is not None  # lease taken, never reported
    _age(owner_engine, "exports")
    assert store.claim_export(max_attempts=1) is None
    job = store.exports_of(doc_id)[0]
    assert job["status"] == "dead" and job["last_error"] == STALE_ERROR


def test_a_result_the_database_refuses_is_a_failure(
    store: Store,
    master: SupplierMaster,
    corpus: Path,
    manifest: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    doc_id, _ = store.add(check(file_bytes(corpus, manifest, "inv-02")), "inv-02.pdf", "t")
    w = make(store, master, max_attempts=1)

    def refuse(*a: Any, **k: Any) -> None:
        raise ValueError("numeric field overflow")

    monkeypatch.setattr(store, "save_result", refuse)
    assert w.process_one()
    doc = store.get(doc_id)
    assert doc["status"] == "failed" and "cannot save the result" in doc["last_error"]


def test_an_unexpected_export_error_is_retried_then_parked(
    store: Store, master: SupplierMaster, corpus: Path, manifest: dict[str, Any]
) -> None:
    doc_id, _ = store.add(check(file_bytes(corpus, manifest, "rcp-01")), "rcp-01.pdf", "t")
    w = make(store, master, sheets=Sheets(KeyError("id"), KeyError("id")), max_attempts=2)
    w.process_one()
    w.export_one()
    job = store.exports_of(doc_id)[0]
    assert job["status"] == "pending" and job["last_error"] == "unexpected KeyError"
    with store.engine.begin() as conn:
        conn.execute(text("UPDATE idp.exports SET next_attempt_at = now()"))
    w.export_one()
    assert store.exports_of(doc_id)[0]["status"] == "dead"


def test_an_override_is_recorded_with_the_open_problems(store: Store) -> None:
    doc_id = _add(store, b"%PDF-1.4 override")
    store.save_result(doc_id, _result())
    assert store.decide(doc_id, True, "rev", {"total": "1"}, "checked by phone", ["duplicate"])
    with store.engine.connect() as conn:
        detail = conn.execute(
            select(audit_log.c.detail).where(audit_log.c.action == "document.approved")
        ).scalar_one()
    assert detail == {"note": "checked by phone", "override": ["duplicate"]}


def test_non_ascii_credentials_are_refused_not_crashed(client: TestClient) -> None:
    page = client.get("/login").text
    r = client.post(
        "/login", data={"username": "Müller", "password": "pässword", "csrf": csrf_of(page)}
    )
    assert r.status_code == 401
    bad = {"Authorization": "Bearer tökén".encode("latin-1")}
    assert client.get("/api/v1/documents/doc_x", headers=bad).status_code == 401
    good = {"Authorization": f"Bearer {API_TOKEN}"}
    assert client.get("/api/v1/documents/doc_x", headers=good).status_code == 404  # past auth


def test_login_throttle_is_per_username(client: TestClient) -> None:
    for _ in range(5):
        page = client.get("/login").text
        client.post("/login", data={"username": "guess", "password": "x", "csrf": csrf_of(page)})
    page = client.get("/login").text
    blocked = client.post(
        "/login", data={"username": "guess", "password": "x", "csrf": csrf_of(page)}
    )
    assert "Too many attempts" in blocked.text
    page = client.get("/login").text
    other = client.post(
        "/login", data={"username": "reviewer", "password": "wrong", "csrf": csrf_of(page)}
    )
    assert "Wrong username or password" in other.text  # another username is not locked out


def test_same_invoice_under_two_keys_is_booked_once(accounting: TestClient) -> None:
    with ThreadPoolExecutor(2) as pool:
        codes = sorted(
            pool.map(
                lambda key: post(accounting, bill(), key=key).status_code,
                ["key-one-a", "key-two-b"],
            )
        )
    assert codes == [201, 409]


def test_frozen_migration_matches_the_table_definitions() -> None:
    """Revision 0001 holds frozen DDL; a change to tables.py must come with a new revision."""
    import importlib.util

    from sqlalchemy.dialects import postgresql
    from sqlalchemy.schema import CreateIndex, CreateTable

    from idp.config import ROOT

    path = ROOT / "migrations" / "versions" / "0001_initial.py"
    spec = importlib.util.spec_from_file_location("rev0001", path)
    assert spec and spec.loader
    rev = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rev)
    dialect = postgresql.dialect()
    expected = []
    for table in metadata.sorted_tables:
        expected.append(str(CreateTable(table).compile(dialect=dialect)))
        for index in sorted(table.indexes, key=lambda i: i.name or ""):
            expected.append(str(CreateIndex(index).compile(dialect=dialect)))

    def norm(sql: str) -> str:
        return " ".join(sql.split())

    assert [norm(s) for s in rev.DDL] == [norm(s) for s in expected]
