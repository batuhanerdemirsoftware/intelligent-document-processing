# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [0.1.0] - 2026-12-08

### Added

- Intake of PDF (text or scanned), PNG, JPEG and TIFF, checked by content; local OCR with Tesseract 5 and deskew; page rendering for the review screen.
- Layout-aware rules for invoices, receipts and contracts in English, German and French; strict schemas; classifier.
- LLM step for missing fields (offline mock, optional Gemini) with schema checks, grounding, retries with backoff and a daily token budget.
- Validation: line, subtotal, tax and total arithmetic; date order; supplier master list by VAT ID or fuzzy name; duplicate invoices; per-field confidence and the auto-approve rule.
- Review app: queue with reasons, side-by-side review with highlighted source regions, edits that re-run every check, approve / reject with audit log, dead-export page, upload API.
- Exports through an outbox: accounting bills API with `Idempotency-Key` (bundled mock with ledger page and fault injection), Google Sheets via a service account, offline CSV + XLSX.
- Synthetic document generator (four invoice layouts, one held out; receipts; contracts; scans and photos) and a field-level eval reproduced in CI.
- Tests: unit, integration against PostgreSQL with the production roles, end-to-end against the running stack.
- CI: lint, types, tests with a coverage gate, eval reproduction, gitleaks, pip-audit, compose smoke test, end-to-end job.

### Fixed after the independent review

A fresh reviewer read the code and docs without the author's context. Its findings and what changed:

- **High:** a document whose result the database refused, or that killed the worker (for example out of memory), stayed in a 10-minute reclaim loop forever. Stale rows are now marked failed once their attempts are used, and a save error goes through the normal retry path.
- **High:** a PDF page with a huge page size was rendered without a pixel limit (pdfium ignores Pillow's guard). Pages and images are now checked against 60 M pixels before rendering or OCR; render errors are a permanent failure.
- **High:** an unexpected export error (malformed accounting response, corrupt `documents.xlsx`) escaped the retry logic and the export was retried forever without ever showing as dead. All export errors now count as attempts and end parked; a corrupt workbook is parked at once; an export whose worker died is parked after its last lease.
- **Medium:** two workers exporting at the same time could lose a row in `documents.xlsx` (read-modify-write); file exports now take a file lock.
- **Medium:** non-ASCII user names, passwords, CSRF tokens or API tokens caused HTTP 500 in `hmac.compare_digest`; all comparisons now use bytes.
- **Medium:** malformed line-item field names, clearing a line cell, out-of-range totals and an over-long line description caused HTTP 500 or silently dropped the line; each is now a message for the reviewer or a schema issue. The tests also showed that specific edit messages ("currency must be EUR, GBP or USD") were replaced by a generic one; fixed.
- **Medium:** the login throttle was keyed on the client address only, so behind a proxy five wrong passwords locked out everyone; it is now keyed on address and user name, and its memory is bounded.
- **Medium:** SECURITY.md overstated the upload limits; corrected.
- **Low:** focus ring contrast on light surfaces (now a dark inner ring as well), the file picker submitting on selection (now an announced "Press Upload"), line-item confidence shown by colour only (now also in text for screen readers), missing `aria-required`, focus returning to the wrong cell after a line edit.
- **Low:** an approval over open problems now records which problems were overridden in the audit log; the accounting mock serialises the duplicate check per vendor invoice, so two different keys cannot book the same invoice twice; revision 0001 holds frozen DDL instead of reading the live table definitions (a test keeps them in step); the README eval row said "four-layout" for the three training layouts.

### Fixed during development

- German held-out-layout invoices were classified as receipts (no keyword matched); the classifier now also counts the buyer's name and a VAT number as invoice evidence.
- The XLSX export left an empty first row above the header (found by a test).
- uvicorn's own log lines were plain text and could be disabled by Alembic's logging setup; they now go through the JSON formatter.
