# Intelligent Document Processing: invoices, receipts and contracts to checked data

[![CI](https://github.com/batuhanerdemirsoftware/intelligent-document-processing/actions/workflows/ci.yml/badge.svg)](https://github.com/batuhanerdemirsoftware/intelligent-document-processing/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
![OCR: Tesseract 5, local](https://img.shields.io/badge/OCR-Tesseract%205%20local-informational)
![mypy strict](https://img.shields.io/badge/mypy-strict-blue)
![coverage gate](https://img.shields.io/badge/coverage%20gate-%E2%89%A580%25-brightgreen)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**PDFs (text or scanned) and photos in, validated data out: layout rules extract the fields, an LLM only fills the gaps and must quote the page, arithmetic, duplicate and supplier checks decide what is safe to book, and a person reviews the rest next to the highlighted source before it goes to the accounting system and a spreadsheet.**

![Demo: a scanned invoice opens with the uncertain field highlighted on the page; the reviewer confirms it, approves, and the bill appears in the accounting system](docs/media/demo.gif)

## What it does

An accounts-payable inbox for a fictional design studio, Alder & Finch Studio GmbH (fictional), with ten fictional suppliers. Everything runs locally with `docker compose up`; no account or paid key is needed.

- **Reads every kind of file.** PDF with a text layer, scanned PDF, PNG, JPEG or TIFF, checked by content (not by file name), up to 20 MB and 20 pages. Pages without a text layer are deskewed and read by Tesseract 5 on the machine itself (English, German, French); every word keeps its position and OCR confidence.
- **Layout-aware rules first.** Words become lines and phrases; labels in three languages ("Invoice no.", "Rechnungsnummer", "N° de facture", …) anchor the values next to or below them; table columns are found from the header row; the supplier is the legal-form name at the top that is not the buyer. Invoices, receipts and contracts each have a strict schema (unknown fields are rejected).
- **An LLM second, and only for gaps.** Fields the rules did not find, or found with low confidence, are asked from the LLM in one JSON call (offline mock by default, Gemini free tier optional). Its answer is schema-checked and **grounded**: a value that cannot be found in the document text is kept at 30 % confidence and flagged, so the LLM alone can never auto-approve a field.
- **Checks that catch real mistakes.** Quantity × unit price = line amount, lines = subtotal, subtotal × rate = tax, subtotal + tax = total; due date after issue date; supplier matched against the master list by VAT ID or fuzzy name (unknown suppliers and VAT mismatches are flagged); the same supplier and invoice number twice is a duplicate. A passed check raises the confidence of the fields it confirms; a failed one lowers it.
- **Per-field confidence and a clear rule for automation.** An invoice or receipt is approved without a person only if every required field is at or above the threshold (0.9) and no check failed. Contracts are always reviewed. Everything else lands in the review queue with the reasons.
- **Side-by-side review.** The page on the left, the fields on the right, uncertain ones first. Hovering or focusing a field lights up the region it was read from; a correction re-runs every check at once; approving over an open problem needs a tick and a reason (kept in the audit log).
- **Exports that never double-book.** Approved invoices are posted to an accounting system (the bundled mock: a bills API with `Idempotency-Key`), and every approved document is appended to a spreadsheet: Google Sheets through a service account, or offline CSV + XLSX files. Exports go through an outbox with retries and exponential backoff; what still fails is listed with the error and a retry button.
- **Synthetic documents and an honest eval.** A generator writes invoices in four layouts (one held out from rule development), receipts and contracts, in three languages, as text PDFs and as degraded scans and photos. [`eval/`](eval) reports field-level precision and recall and the "auto-approved but wrong" rate.

| Arithmetic error: the line is highlighted on the page | Scan: OCR confidence per field |
|---|---|
| ![Review screen of an invoice whose first line does not add up, with the line highlighted on the page](docs/media/01-review-line-error.png) | ![Review screen of a scanned invoice; the invoice number is highlighted on the page and shown with its confidence](docs/media/02-review-scanned.png) |
| **Review queue with the reason for each document** | **Duplicate invoice caught** |
| ![The review queue: documents to check with type, supplier, total and the reason they need a person](docs/media/03-queue.png) | ![A re-sent invoice flagged as a possible duplicate with a link to the earlier document](docs/media/04-duplicate.png) |

## How it works

```mermaid
flowchart LR
    U["Upload<br/>UI or API"] --> Q[("PostgreSQL<br/>documents · outbox")]
    Q --> W["Worker"]
    W --> R["Read<br/>text layer or<br/>deskew + Tesseract"]
    R --> C["Classify<br/>invoice · receipt · contract"]
    C --> X["Layout rules"]
    X -->|"missing or unsure"| L["LLM (mock or Gemini)<br/>schema + grounding"]
    X & L --> V["Checks<br/>arithmetic · dates · master list · duplicates"]
    V -->|"all fields ≥ 0.9, no failed check"| A["Auto-approved"]
    V -->|otherwise| H["Review UI"]
    H -->|approve| A
    A --> O["Outbox"] --> ACC["Accounting API<br/>(Idempotency-Key)"] & S["Google Sheets<br/>or CSV + XLSX"]
```

Details, trade-offs and the data model are in [ARCHITECTURE.md](ARCHITECTURE.md); the threat model is in [SECURITY.md](SECURITY.md).

## Results on the synthetic corpus

58 generated documents (46 invoices, 6 receipts, 6 contracts; 30 % scans or photos; English, German, French), with planted problems. Reproduced by CI on every push ([`eval/report.md`](eval/report.md)).

| | Rules only | Rules + mock LLM |
|---|---|---|
| Document type correct | 58/58 | 58/58 |
| Field precision / recall (all fields) | 0.989 / 0.901 | 0.990 / 0.926 |
| Invoices in the three training layouts, text and scanned | 1.0 / 1.0 | 1.0 / 1.0 |
| **Invoices in the held-out layout** (labels never seen by the rules) | 1.0 / **0.30** | 1.0 / **0.60** |
| Receipts photographed | 0.889 / 0.889 | 0.889 / 0.889 |
| Auto-approved | 28 | 28 |
| **Auto-approved but wrong** | **0** | **0** |
| Planted duplicates / line errors / unknown suppliers caught | 2/2, 2/2, 2/2 | 2/2, 2/2, 2/2 |

Read this honestly: the rules were written against the first three layouts, so their perfect scores say little about a new supplier's layout. The held-out row does: with unseen labels the rules find about a third of the fields, the documents go to review instead of being approved, and nothing wrong was auto-approved. The mock LLM is a deterministic stand-in, not a real model; see [Limitations](#limitations).

## Quick start

Needs Docker with Compose v2. Ports are bound to 127.0.0.1.

```bash
cp .env.example .env          # demo values; change every password for anything but a local demo
docker compose up -d --build --wait
docker compose run --rm cli seed    # generates and uploads the 14 demo documents
```

- Review app: http://localhost:8400 (user `reviewer`, password `REVIEWER_PASSWORD` from `.env`)
- Mock accounting system (ledger of booked bills): http://localhost:8401
- Spreadsheet export (file mode): `docker compose cp worker:/exports ./exports` copies `invoices.csv`, `receipts.csv`, `contracts.csv` and `documents.xlsx`
- Upload from a script: `curl -H "Authorization: Bearer $API_TOKEN" -F file=@invoice.pdf localhost:8400/api/v1/documents` (an identical file returns the existing document)

Switching to Gemini, Google Sheets or your own accounting system is a few lines in `.env`: see [docs/CUSTOMIZE.md](docs/CUSTOMIZE.md). Send only synthetic documents, or documents you are allowed to share, to a free LLM tier.

## Reliability and security decisions

- **Idempotent at every step:** a file is stored once (SHA-256), each document is claimed by one worker (`FOR UPDATE SKIP LOCKED`), each export target is one outbox row, and the accounting call carries the document id as `Idempotency-Key`; the spreadsheet adapters skip a document id that is already in the sheet.
- **Retries with backoff, never silent loss:** a crashed read is retried with exponential backoff, a stale "processing" row is taken back after 10 minutes and marked failed once its attempts are used (so a file that crashes the worker cannot loop); LLM rate limits are retried twice (1 s, 4 s) and then the document simply goes to review; a refused export (bad data, unknown vendor, bad credentials) is parked at once; a temporary or unexpected one is retried up to 5 times and then parked; several workers can share the export folder (file lock).
- **The LLM is fenced and budgeted:** the document is passed as data between tags (fake closing tags are stripped), the answer must be a JSON object with known keys only, every value must be found in the document, and a daily token budget turns the LLM step off when spent. Only token counts and field names are logged, never the document text.
- **Least privilege:** the app and worker use a role that can read and write rows but cannot change the schema or delete anything; edits, LLM calls and the audit log are append-only for it. The accounting mock has its own role and database.
- **Review UI:** constant-time login with throttling, `SameSite=Strict` session cookie, CSRF token on every form, a fresh session on login, strict Content-Security-Policy (no inline scripts or styles; the highlight boxes are SVG attributes), spreadsheet-formula injection quoted on export.
- **Structured JSON logs** with secret redaction (uvicorn's own lines included), `/health` on both services (503 when the database is down), and the failure paths above covered by tests (`tests/integration/test_failure_paths.py` holds the ones the independent review found).

## Tests and quality

| Check | Result |
|---|---|
| Unit + integration tests (real PostgreSQL with the production roles, real Tesseract) | 171 passed |
| Branch coverage of `src/idp` (generator excluded), gate 80 % | 94 % |
| End-to-end against the running stack (fault injection on the accounting API) | 6 passed |
| `ruff`, `mypy --strict` | clean |
| `gitleaks` (full history), `pip-audit` (locked runtime dependencies) | clean |
| Eval reproduced from scratch in CI | identical report |

```bash
make test   # unit + integration in the dev image (PostgreSQL started for you)
make e2e    # stack with fault injection, then the end-to-end suite
make lint   # ruff + mypy
make eval   # regenerate the corpus and eval/report.*
```

## Limitations

- **The corpus is synthetic and made by the same project as the rules.** Real supplier documents (stamps, handwriting, multi-column layouts, tables split across pages, low-quality phone photos) are not represented; expect results closer to the held-out row than to the seen-layout rows on a new client's documents until the label tables are extended for them.
- **The default LLM is a mock.** It reads labels with regular expressions so the pipeline can be tested offline; it is not a measure of what a real model would add. The Gemini adapter is tested against a mocked HTTP API only.
- **One line-item table per document**, on one page; line items that continue on the next page are not joined. Receipts with OCR noise in item names lose those items (receipt line recall 0.8).
- **OCR:** deskew corrects up to ±2°; perspective (a photo taken at an angle) is not corrected. Highlight boxes on scans are aligned with the deskewed page, which can differ slightly from the original.
- **Languages and currencies:** English, German, French; EUR, GBP, USD.
- **Duplicates** are found by supplier and invoice number; two different numbers for the same delivery are not detected.
- **One shared reviewer account** without roles or 2FA; the login throttle is per process. Files are stored in PostgreSQL, which suits demo volumes; use object storage for production.
- **The accounting system is a generic bills API.** Xero, QuickBooks or DATEV need their own small adapter (the export interface is one method); Google Sheets is tested against a mocked API, not a live sheet.

## Project layout

```
src/idp/
  documents/     file checks, text layer, OCR with deskew, page rendering
  extraction/    parsers, label anchors, invoice / receipt / contract rules, classifier
  llm/           mock and Gemini providers, prompt, schema check, grounding
  validation/    arithmetic and date checks, supplier master list
  pipeline.py    rules → LLM → checks → decision (also re-run after each edit)
  db/            tables, store (queue, outbox, audit)
  worker.py      processing and exports with retries
  web/           review app (FastAPI + Jinja, no build step), design system in static/
  export/        accounting client, Google Sheets and CSV/XLSX adapters
  accounting_mock/  stand-in accounting system
  synth/         synthetic document generator
eval/            eval reports (rules + mock LLM, rules only)
tests/           unit, integration (PostgreSQL), e2e (running stack)
capture/         screenshot, GIF and cover capture (headless Chromium in a container)
```

## License

MIT, see [LICENSE](LICENSE). Fonts in `src/idp/web/static/fonts` are under the SIL Open Font License (license files next to them). All companies, people and documents in this repository are fictional.
