"""All database access of the app and the worker."""

from __future__ import annotations

import secrets
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import Engine, func, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from idp.db.tables import audit_log, documents, exports, field_edits, files, llm_calls
from idp.documents.reader import Upload
from idp.llm.extract import LlmCall

STALE_AFTER = timedelta(minutes=10)  # a "processing" row older than this belongs to a dead worker
EXPORT_TARGETS = {"invoice": ("accounting", "sheet"), "receipt": ("sheet",), "contract": ("sheet",)}
SUMMARY_COLUMNS = [
    documents.c.id,
    documents.c.filename,
    documents.c.status,
    documents.c.doc_type,
    documents.c.supplier_name,
    documents.c.invoice_number,
    documents.c.total,
    documents.c.issue_date,
    documents.c.created_at,
    documents.c.updated_at,
    documents.c.reasons,
    documents.c.language,
    documents.c.ocr,
]


def now() -> Any:
    """Database time (one clock for every worker)."""
    return func.now()


def new_id() -> str:
    """Short random document id."""
    return "doc_" + secrets.token_hex(6)


STALE_ERROR = "Stopped while working on it (worker crash or out of memory) after the last attempt."


class Store:
    """Thin layer over SQLAlchemy Core; each method is one transaction."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    # ---------------------------------------------------------------- intake
    def add(self, upload: Upload, filename: str, actor: str) -> tuple[str, bool]:
        """Store a new file (queued) or return the id of the identical file stored before."""
        with self.engine.begin() as conn:
            doc_id = conn.execute(
                pg_insert(documents)
                .values(
                    id=new_id(),
                    sha256=upload.sha256,
                    filename=filename[:200],
                    media_type=upload.media_type,
                    size_bytes=len(upload.data),
                )
                .on_conflict_do_nothing(index_elements=["sha256"])
                .returning(documents.c.id)
            ).scalar()
            if doc_id is None:
                existing = conn.execute(
                    select(documents.c.id).where(documents.c.sha256 == upload.sha256)
                ).scalar_one()
                return existing, False
            conn.execute(insert(files).values(document_id=doc_id, data=upload.data))
            conn.execute(
                insert(audit_log).values(
                    action="document.uploaded",
                    actor=actor,
                    document_id=doc_id,
                    detail={"filename": filename[:200]},
                )
            )
        return doc_id, True

    # ---------------------------------------------------------------- processing queue
    def claim(self, max_attempts: int = 5) -> tuple[str, bytes, str] | None:
        """Take the next due document (row lock + status change in one statement).

        A row left in `processing` (worker crash, out of memory) is taken back after
        STALE_AFTER; once it has used all its attempts it is marked failed instead, so a
        document that kills the worker cannot loop forever.
        """
        with self.engine.begin() as conn:
            stale = (
                documents.c.status == "processing",
                documents.c.updated_at < now() - STALE_AFTER,
            )
            gave_up = conn.execute(
                update(documents)
                .where(*stale, documents.c.attempts >= max_attempts)
                .values(status="failed", last_error=STALE_ERROR, updated_at=now())
                .returning(documents.c.id)
            ).all()
            for (gone,) in gave_up:
                conn.execute(
                    insert(audit_log).values(
                        action="document.failed",
                        actor="worker",
                        document_id=gone,
                        detail={"error": STALE_ERROR},
                    )
                )
            conn.execute(
                update(documents)
                .where(*stale)
                .values(status="queued", next_attempt_at=now(), updated_at=now())
            )
            due = (
                select(documents.c.id)
                .where(documents.c.status == "queued", documents.c.next_attempt_at <= now())
                .order_by(documents.c.next_attempt_at)
                .limit(1)
                .with_for_update(skip_locked=True)
                .scalar_subquery()
            )
            row = conn.execute(
                update(documents)
                .where(documents.c.id == due)
                .values(status="processing", attempts=documents.c.attempts + 1, updated_at=now())
                .returning(documents.c.id, documents.c.media_type)
            ).first()
            if row is None:
                return None
            data = conn.execute(
                select(files.c.data).where(files.c.document_id == row.id)
            ).scalar_one()
        return row.id, bytes(data), row.media_type

    def save_result(self, doc_id: str, result: dict[str, Any]) -> None:
        """Store the extraction and the decision; auto-approved documents go to the outbox."""
        with self.engine.begin() as conn:
            conn.execute(
                update(documents)
                .where(documents.c.id == doc_id)
                .values(**result, last_error=None, updated_at=now())
            )
            if result["status"] == "auto_approved":
                self._enqueue(conn, doc_id, result["doc_type"])
            conn.execute(
                insert(audit_log).values(
                    action="document.processed",
                    actor="worker",
                    document_id=doc_id,
                    detail={"status": result["status"], "reasons": result.get("reasons") or []},
                )
            )

    def fail(
        self, doc_id: str, error: str, max_attempts: int, base_seconds: int, permanent: bool = False
    ) -> str:
        """Record a processing error: retry with exponential backoff, or give up."""
        with self.engine.begin() as conn:
            attempts = conn.execute(
                select(documents.c.attempts).where(documents.c.id == doc_id)
            ).scalar_one()
            give_up = permanent or attempts >= max_attempts
            status = "failed" if give_up else "queued"
            conn.execute(
                update(documents)
                .where(documents.c.id == doc_id)
                .values(
                    status=status,
                    last_error=error[:500],
                    updated_at=now(),
                    next_attempt_at=now() + timedelta(seconds=base_seconds * 2 ** (attempts - 1)),
                )
            )
            conn.execute(
                insert(audit_log).values(
                    action=f"document.{status}",
                    actor="worker",
                    document_id=doc_id,
                    detail={"error": error[:500]},
                )
            )
        return status

    def retry(self, doc_id: str, actor: str) -> bool:
        """Reviewer action: process a failed document again."""
        with self.engine.begin() as conn:
            done = conn.execute(
                update(documents)
                .where(documents.c.id == doc_id, documents.c.status == "failed")
                .values(status="queued", attempts=0, next_attempt_at=now(), updated_at=now())
            ).rowcount
            if done:
                conn.execute(
                    insert(audit_log).values(
                        action="document.retry", actor=actor, document_id=doc_id
                    )
                )
        return bool(done)

    def duplicate_of(self, doc_id: str, key: dict[str, Any]) -> str | None:
        """Find an earlier, not rejected document with the same supplier and invoice number."""
        if not key.get("supplier_name") or not key.get("invoice_number"):
            return None
        with self.engine.connect() as conn:
            found: str | None = conn.execute(
                select(documents.c.id)
                .where(
                    documents.c.id != doc_id,
                    func.lower(documents.c.supplier_name) == str(key["supplier_name"]).lower(),
                    documents.c.invoice_number == str(key["invoice_number"]),
                    documents.c.status.not_in(("rejected", "failed")),
                )
                .order_by(documents.c.created_at)
                .limit(1)
            ).scalar()
        return found

    # ---------------------------------------------------------------- LLM budget
    def tokens_today(self) -> int:
        """Tokens spent on LLM calls since midnight (database time)."""
        with self.engine.connect() as conn:
            used = conn.execute(
                select(
                    func.coalesce(func.sum(llm_calls.c.input_tokens + llm_calls.c.output_tokens), 0)
                ).where(llm_calls.c.at >= func.date_trunc("day", now()))
            ).scalar_one()
        return int(used)

    def record_llm(self, doc_id: str, call: LlmCall) -> None:
        """Log one LLM call: provider, fields asked, tokens; never the document text."""
        with self.engine.begin() as conn:
            conn.execute(
                insert(llm_calls).values(
                    document_id=doc_id,
                    provider=call.provider,
                    model=call.model,
                    fields=call.fields,
                    input_tokens=call.input_tokens,
                    output_tokens=call.output_tokens,
                    ok="yes" if call.ok else "no",
                    error=call.error,
                )
            )

    # ---------------------------------------------------------------- review
    def get(self, doc_id: str) -> dict[str, Any] | None:
        """One document without its file."""
        with self.engine.connect() as conn:
            row = conn.execute(select(documents).where(documents.c.id == doc_id)).first()
        return dict(row._mapping) if row else None

    def file(self, doc_id: str) -> bytes | None:
        """Return the stored original."""
        with self.engine.connect() as conn:
            data = conn.execute(select(files.c.data).where(files.c.document_id == doc_id)).scalar()
        return bytes(data) if data is not None else None

    def recent(self, status: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        """Newest first, optionally one status (or the "review" group)."""
        query = (
            select(*SUMMARY_COLUMNS)
            .order_by(documents.c.created_at.desc(), documents.c.id)
            .limit(limit)
        )
        if status == "review":
            query = query.where(documents.c.status == "needs_review")
        elif status == "done":
            query = query.where(documents.c.status.in_(("approved", "auto_approved")))
        elif status:
            query = query.where(documents.c.status == status)
        with self.engine.connect() as conn:
            return [dict(r._mapping) for r in conn.execute(query)]

    def save_edit(
        self,
        doc_id: str,
        extraction: dict[str, Any],
        field_name: str,
        old: Any,
        new: Any,
        old_conf: float,
        actor: str,
        reasons: list[str],
        data: dict[str, Any] | None,
    ) -> bool:
        """Store an edited extraction and its audit trail (only while it is under review)."""
        with self.engine.begin() as conn:
            done = conn.execute(
                update(documents)
                .where(documents.c.id == doc_id, documents.c.status == "needs_review")
                .values(
                    extraction=extraction,
                    reasons=reasons,
                    data=data,
                    **_key_columns(extraction),
                    updated_at=now(),
                )
            ).rowcount
            if done:
                conn.execute(
                    insert(field_edits).values(
                        document_id=doc_id,
                        field=field_name,
                        old_value=None if old is None else str(old),
                        new_value=None if new is None else str(new),
                        old_confidence=Decimal(str(round(old_conf, 3))),
                        actor=actor,
                    )
                )
        return bool(done)

    def decide(
        self,
        doc_id: str,
        approve: bool,
        actor: str,
        data: dict[str, Any] | None,
        note: str = "",
        overridden: list[str] | None = None,
    ) -> bool:
        """Approve (then export) or reject a document under review; one decision only."""
        status = "approved" if approve else "rejected"
        with self.engine.begin() as conn:
            row = conn.execute(
                update(documents)
                .where(documents.c.id == doc_id, documents.c.status == "needs_review")
                .values(
                    status=status,
                    data=data if approve else None,
                    reviewed_by=actor,
                    reviewed_at=now(),
                    updated_at=now(),
                )
                .returning(documents.c.doc_type)
            ).first()
            if row is None:
                return False
            if approve:
                self._enqueue(conn, doc_id, row.doc_type)
            conn.execute(
                insert(audit_log).values(
                    action=f"document.{status}",
                    actor=actor,
                    document_id=doc_id,
                    detail={"note": note[:500], "override": overridden or []},
                )
            )
        return True

    def edits(self, doc_id: str) -> list[dict[str, Any]]:
        """Return the field edit history of a document."""
        with self.engine.connect() as conn:
            rows = conn.execute(
                select(field_edits)
                .where(field_edits.c.document_id == doc_id)
                .order_by(field_edits.c.id)
            )
            return [dict(r._mapping) for r in rows]

    # ---------------------------------------------------------------- export outbox
    @staticmethod
    def _enqueue(conn: Any, doc_id: str, doc_type: str) -> None:
        for target in EXPORT_TARGETS.get(doc_type, ()):
            conn.execute(
                pg_insert(exports)
                .values(document_id=doc_id, target=target)
                .on_conflict_do_nothing(index_elements=["document_id", "target"])
            )

    def claim_export(self, max_attempts: int = 5) -> dict[str, Any] | None:
        """Claim the next due export with its document's data (locked against other workers).

        Each claim counts as an attempt and holds a 5-minute lease. A pending export whose
        lease ran out after its last attempt (the worker died mid-export) is parked as dead.
        """
        with self.engine.begin() as conn:
            conn.execute(
                update(exports)
                .where(
                    exports.c.status == "pending",
                    exports.c.next_attempt_at <= now(),
                    exports.c.attempts >= max_attempts,
                )
                .values(status="dead", last_error=STALE_ERROR, updated_at=now())
            )
            row = conn.execute(
                select(
                    exports,
                    documents.c.data,
                    documents.c.doc_type,
                    documents.c.filename,
                    documents.c.supplier_id,
                )
                .join(documents, documents.c.id == exports.c.document_id)
                .where(exports.c.status == "pending", exports.c.next_attempt_at <= now())
                .order_by(exports.c.next_attempt_at)
                .limit(1)
                .with_for_update(of=exports, skip_locked=True)
            ).first()
            if row is None:
                return None
            conn.execute(
                update(exports)
                .where(exports.c.id == row.id)
                .values(
                    attempts=exports.c.attempts + 1,
                    updated_at=now(),
                    next_attempt_at=now() + timedelta(minutes=5),
                )
            )  # lease
            return dict(row._mapping) | {"attempts": row.attempts + 1}

    def export_done(self, export_id: int, external_id: str) -> None:
        """Delivered; mark the document exported when every target is done."""
        with self.engine.begin() as conn:
            doc_id = conn.execute(
                update(exports)
                .where(exports.c.id == export_id)
                .values(status="done", external_id=external_id, last_error=None, updated_at=now())
                .returning(exports.c.document_id)
            ).scalar_one()
            open_ = conn.execute(
                select(func.count()).where(
                    exports.c.document_id == doc_id, exports.c.status != "done"
                )
            ).scalar_one()
            if open_ == 0:
                conn.execute(
                    update(documents)
                    .where(documents.c.id == doc_id)
                    .values(status="exported", updated_at=now())
                )

    def export_failed(
        self,
        export_id: int,
        error: str,
        max_attempts: int,
        base_seconds: int,
        permanent: bool = False,
    ) -> str:
        """Retry later with backoff, or park it as dead (visible in the UI, retry by hand)."""
        with self.engine.begin() as conn:
            attempts = conn.execute(
                select(exports.c.attempts).where(exports.c.id == export_id)
            ).scalar_one()
            dead = permanent or attempts >= max_attempts
            conn.execute(
                update(exports)
                .where(exports.c.id == export_id)
                .values(
                    status="dead" if dead else "pending",
                    last_error=error[:500],
                    updated_at=now(),
                    next_attempt_at=now() + timedelta(seconds=base_seconds * 2 ** (attempts - 1)),
                )
            )
        return "dead" if dead else "pending"

    def retry_export(self, export_id: int, actor: str) -> bool:
        """Reviewer action: try a dead export again."""
        with self.engine.begin() as conn:
            row = conn.execute(
                update(exports)
                .where(exports.c.id == export_id, exports.c.status == "dead")
                .values(status="pending", attempts=0, next_attempt_at=now(), updated_at=now())
                .returning(exports.c.document_id)
            ).first()
            if row:
                conn.execute(
                    insert(audit_log).values(
                        action="export.retry",
                        actor=actor,
                        document_id=row.document_id,
                        detail={"export_id": export_id},
                    )
                )
        return row is not None

    def exports_of(self, doc_id: str) -> list[dict[str, Any]]:
        """Export rows of one document."""
        with self.engine.connect() as conn:
            rows = conn.execute(
                select(exports).where(exports.c.document_id == doc_id).order_by(exports.c.target)
            )
            return [dict(r._mapping) for r in rows]

    def dead_exports(self) -> list[dict[str, Any]]:
        """List exports that gave up, newest first."""
        with self.engine.connect() as conn:
            rows = conn.execute(
                select(exports, documents.c.filename)
                .join(documents, documents.c.id == exports.c.document_id)
                .where(exports.c.status == "dead")
                .order_by(exports.c.updated_at.desc())
            )
            return [dict(r._mapping) for r in rows]

    # ---------------------------------------------------------------- misc
    def audit(self, action: str, actor: str, doc_id: str | None = None, **detail: Any) -> None:
        """Append to the audit log."""
        with self.engine.begin() as conn:
            conn.execute(
                insert(audit_log).values(
                    action=action, actor=actor, document_id=doc_id, detail=detail
                )
            )

    def counts(self) -> dict[str, int]:
        """Documents per status, plus dead exports."""
        with self.engine.connect() as conn:
            rows = conn.execute(
                select(documents.c.status, func.count()).group_by(documents.c.status)
            )
            out = {r[0]: int(r[1]) for r in rows}
            out["dead_exports"] = int(
                conn.execute(select(func.count()).where(exports.c.status == "dead")).scalar_one()
            )
        return out

    def ping(self) -> None:
        """Health check."""
        with self.engine.connect() as conn:
            conn.execute(text("SELECT 1"))


def _key_columns(extraction: dict[str, Any]) -> dict[str, Any]:
    """Denormalised columns for lists and duplicate lookups."""
    f = extraction.get("fields", {})

    def v(name: str) -> Any:
        return (f.get(name) or {}).get("value")

    total = v("total")
    issued = v("issue_date") or v("receipt_date") or v("effective_date")
    return {
        "supplier_name": v("supplier_name") or v("merchant_name") or v("party_a"),
        "supplier_id": v("supplier_id"),
        "invoice_number": v("invoice_number"),
        "total": Decimal(total) if total else None,
        "issue_date": date.fromisoformat(issued) if issued else None,
    }


def key_columns(extraction: dict[str, Any]) -> dict[str, Any]:
    """Public alias used by the worker."""
    return _key_columns(extraction)
