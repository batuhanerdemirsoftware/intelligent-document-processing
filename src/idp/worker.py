"""The worker: processes queued documents, then delivers exports, with retries and backoff."""

from __future__ import annotations

import signal
import time
from dataclasses import dataclass
from functools import partial
from typing import Any

from idp.config import AppSettings
from idp.db.store import Store, key_columns
from idp.documents.reader import RejectedError, Upload, read
from idp.export.accounting import AccountingClient
from idp.export.errors import ExportError, PermanentExportError
from idp.export.rows import row
from idp.export.sheets import FileSheets, GoogleSheets, SheetBackend
from idp.llm.base import Provider
from idp.logging import get_logger
from idp.pipeline import Policy, process
from idp.validation.suppliers import SupplierMaster

log = get_logger(__name__)


@dataclass
class Worker:
    """One worker process; several can run side by side (rows are claimed with SKIP LOCKED)."""

    store: Store
    settings: AppSettings
    master: SupplierMaster
    llm: Provider | None
    accounting: AccountingClient
    sheets: SheetBackend
    stopping: bool = False

    def llm_allowed(self) -> bool:
        """Whether today's LLM token budget has room."""
        budget = self.settings.llm_daily_token_budget
        return budget == 0 or self.store.tokens_today() < budget

    def process_one(self) -> bool:
        """Process the next queued document; False if there was none."""
        claimed = self.store.claim(self.settings.max_attempts)
        if claimed is None:
            return False
        doc_id, data, media = claimed
        started = time.monotonic()
        try:
            doc = read(Upload(data, media, ""))
            outcome = process(
                doc,
                master=self.master,
                buyer_name=self.settings.buyer_name,
                llm=self.llm,
                llm_allowed=self.llm_allowed,
                duplicate_of=partial(self.store.duplicate_of, doc_id),
                policy=Policy(threshold=self.settings.auto_approve_threshold),
            )
        except RejectedError as exc:
            self.store.fail(
                doc_id,
                str(exc),
                self.settings.max_attempts,
                self.settings.retry_base_seconds,
                permanent=True,
            )
            log.warning("document.rejected", document_id=doc_id, error=str(exc))
            return True
        except Exception as exc:
            status = self.store.fail(
                doc_id,
                f"{type(exc).__name__}: {exc}",
                self.settings.max_attempts,
                self.settings.retry_base_seconds,
            )
            log.exception("document.error", document_id=doc_id, next=status)
            return True
        try:  # a result the database refuses (e.g. an out-of-range total) is a failure too
            for call in outcome.llm_calls:
                self.store.record_llm(doc_id, call)
            extraction = outcome.extraction.to_json()
            extraction["pages"] = [
                {"angle": p.angle, "ocr": p.ocr, "ratio": round(p.height / max(p.width, 1), 4)}
                for p in doc.pages
            ]
            self.store.save_result(
                doc_id,
                {
                    "status": outcome.decision,
                    "doc_type": outcome.extraction.doc_type,
                    "language": outcome.extraction.language,
                    "pages": len(doc.pages),
                    "ocr": "yes" if doc.ocr else "no",
                    "extraction": extraction,
                    "data": outcome.data,
                    "reasons": outcome.reasons,
                    "duplicate_of": outcome.duplicate_of,
                    **key_columns(extraction),
                },
            )
        except Exception as exc:
            status = self.store.fail(
                doc_id,
                f"cannot save the result: {type(exc).__name__}",
                self.settings.max_attempts,
                self.settings.retry_base_seconds,
            )
            log.exception("document.save_error", document_id=doc_id, next=status)
            return True
        log.info(
            "document.processed",
            document_id=doc_id,
            status=outcome.decision,
            doc_type=outcome.extraction.doc_type,
            ocr=doc.ocr,
            pages=len(doc.pages),
            llm_calls=len(outcome.llm_calls),
            ms=round((time.monotonic() - started) * 1000),
        )
        return True

    def export_one(self) -> bool:
        """Deliver the next due export; False if there was none."""
        job = self.store.claim_export(self.settings.max_attempts)
        if job is None:
            return False
        data: dict[str, Any] = job["data"] or {}
        doc = self.store.get(job["document_id"]) or {}
        approved_by = doc.get("reviewed_by") or "auto"
        try:
            if job["target"] == "accounting":
                ref = self.accounting.post_bill(job["document_id"], job["supplier_id"], data)
            else:
                ref = self.sheets.append(
                    job["doc_type"], row(job["doc_type"], job["document_id"], data, approved_by)
                )
        except PermanentExportError as exc:
            self.store.export_failed(
                job["id"],
                str(exc),
                self.settings.max_attempts,
                self.settings.retry_base_seconds,
                permanent=True,
            )
            log.warning("export.dead", export_id=job["id"], target=job["target"], error=str(exc))
            return True
        except Exception as exc:  # ExportError, and anything unexpected: retried, then parked
            error = str(exc) if isinstance(exc, ExportError) else f"unexpected {type(exc).__name__}"
            status = self.store.export_failed(
                job["id"], error, self.settings.max_attempts, self.settings.retry_base_seconds
            )
            log.warning(
                "export.retry",
                export_id=job["id"],
                target=job["target"],
                error=error,
                next=status,
                attempt=job["attempts"],
                exc_info=not isinstance(exc, ExportError),
            )
            return True
        self.store.export_done(job["id"], ref)
        log.info("export.done", export_id=job["id"], target=job["target"], ref=ref)
        return True

    def run(self) -> None:
        """Loop until SIGTERM/SIGINT; finishes the current item before stopping."""

        def stop(*_: object) -> None:
            self.stopping = True

        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        log.info(
            "worker.started", llm=self.llm.name if self.llm else "none", sheets=self.sheets.name
        )
        while not self.stopping:
            busy = False
            try:
                busy = self.process_one() | self.export_one()
            except Exception:
                log.exception("worker.loop_error")
                time.sleep(self.settings.worker_poll_seconds * 3)
            if not busy:
                time.sleep(self.settings.worker_poll_seconds)
        log.info("worker.stopped")


def sheets_backend(settings: AppSettings) -> SheetBackend:
    """Build the spreadsheet backend from SHEET_BACKEND."""
    if settings.sheet_backend == "google":
        if settings.google_service_account_file is None:
            raise ValueError("GOOGLE_SERVICE_ACCOUNT_FILE is required for SHEET_BACKEND=google")
        return GoogleSheets(settings.google_sheet_id, settings.google_service_account_file)
    return FileSheets(settings.export_dir)
