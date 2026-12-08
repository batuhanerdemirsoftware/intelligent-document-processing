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

### Fixed during development

- German held-out-layout invoices were classified as receipts (no keyword matched); the classifier now also counts the buyer's name and a VAT number as invoice evidence.
- The XLSX export left an empty first row above the header (found by a test).
- uvicorn's own log lines were plain text and could be disabled by Alembic's logging setup; they now go through the JSON formatter.
