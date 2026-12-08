# Architecture

The system is a queue with two consumers. The **review app** accepts files and shows people what needs them; the **worker** reads documents, runs the pipeline and delivers exports. They share one PostgreSQL schema and nothing else: no message broker, no object store, no build step for the UI. The **accounting mock** stands in for the client's accounting system and is reached only over HTTP, like the real one would be.

## Components

```mermaid
flowchart TB
    subgraph app["app · FastAPI + Jinja (role idp_app)"]
        UP["upload: UI + /api/v1/documents"]
        RV["review: page images, fields,<br/>edits re-run checks, approve / reject"]
        EX["exports page: dead exports + retry"]
        HL["/health"]
    end
    subgraph worker["worker · N replicas (role idp_app)"]
        P["pipeline<br/>read → classify → rules → LLM → checks → decide"]
        D["export delivery<br/>retries + backoff"]
    end
    DB[("PostgreSQL 17<br/>idp: documents · files · exports<br/>field_edits · llm_calls · audit_log")]
    ACC["accounting-mock · bills API<br/>(role acct_mock, own database)"]
    SH["Google Sheets API<br/>or CSV + XLSX volume"]
    LLM["LLM: mock or Gemini"]
    UP & RV & EX --> DB
    P & D --> DB
    P -.->|"gaps only, fenced text"| LLM
    D -->|"Bearer + Idempotency-Key"| ACC
    D --> SH
```

| Service | Network | Port (localhost only) | Notes |
|---|---|---|---|
| `app` | default + backend | 8400 | review UI and upload API; read-only filesystem, no capabilities |
| `worker` | default + backend | none | default network only for the optional Gemini / Google APIs; scale with `--scale worker=N` (queue rows are claimed with `SKIP LOCKED`; file exports take a file lock) |
| `accounting-mock` | default + backend | 8401 | Bearer API + read-only ledger page; optional fault injection for tests |
| `db` | backend (internal) | none | one role per service |
| `migrate` | backend | none | Alembic as `idp_owner`, then exits |

## One document, start to end

```mermaid
sequenceDiagram
    autonumber
    participant C as Client (UI or API)
    participant A as app
    participant DB as PostgreSQL
    participant W as worker
    participant L as LLM
    participant R as Reviewer
    participant X as Accounting / Sheet
    C->>A: file
    A->>A: check by content (type, size), SHA-256
    A->>DB: insert document + file (once per hash)
    W->>DB: claim next (FOR UPDATE SKIP LOCKED)
    W->>W: text layer, or render 300 dpi → deskew → Tesseract
    W->>W: classify · layout rules (labels, columns, supplier)
    W->>L: only missing / unsure fields, document fenced
    L-->>W: JSON → schema check → grounded in the text?
    W->>W: arithmetic · dates · master list · duplicate · schema
    alt every required field ≥ 0.9 and no failed check (invoice, receipt)
        W->>DB: auto_approved + outbox rows
    else
        W->>DB: needs_review + reasons
        R->>A: corrects fields (all checks re-run) · approves
        A->>DB: approved + outbox rows
    end
    W->>X: deliver each outbox row (retry, backoff)
    W->>DB: exported
```

## Document states

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> processing: claimed
    processing --> queued: crash · retry after 30 s, 60 s, 120 s …
    processing --> failed: unreadable file, or max attempts
    failed --> queued: reviewer retries
    processing --> auto_approved
    processing --> needs_review
    needs_review --> approved: reviewer
    needs_review --> rejected: reviewer
    auto_approved --> exported: every outbox row delivered
    approved --> exported
```

Each export row has its own small state machine: `pending` → `done`, or `pending` → (retry with backoff) → `dead` after 5 attempts or at once on a permanent error (HTTP 4xx other than 429, an unknown vendor, bad credentials). A dead export is shown on the Exports page and can be retried by hand; the document stays `approved` until all its rows are done.

## Extraction

| Step | How | Why this way |
|---|---|---|
| Read | pdfplumber words when the page has a text layer (≥ 25 characters); otherwise pdfium renders the page at 300 dpi, a projection-profile search finds the skew (±2°), Tesseract 5 `image_to_data` returns words, boxes and confidences | a text layer is exact and free; OCR only where needed. Deskew fixed most line-merging errors on the scans |
| Layout | words → lines (vertical overlap) → phrases (a gap wider than 1.6 characters splits) | labels and values are phrases; tables are rows of phrases |
| Labels | per-language label tables; the longest label wins ("Total HT" before "Total"); the value is in the same phrase, the next phrase to the right, or just below | robust to the three layouts without coordinates per template |
| Tables | header columns from the right edges of the header words; a row needs at least one number; quantity is derived when amount ÷ unit price is whole or half | works for left- and right-aligned columns |
| Supplier | legal-form names (GmbH, Ltd, SARL, …) in the top 35 % of the page that are not the buyer; a wrapped name is joined with the line above | the buyer's own name is on every invoice |
| LLM | asked only for missing or < 0.5 fields; one JSON call with the field descriptions; the value must be found in the text (dates and amounts in any printed format) | the LLM covers new layouts without being trusted: an ungrounded value is kept at 0.3 and flagged |
| Checks | arithmetic with a 1-cent tolerance; master list by VAT ID, else name similarity ≥ 88 (token sort ratio) | a passed check raises the confidence of the fields it confirms to 0.98, a failed one caps them at 0.5 |

## Data model

```mermaid
erDiagram
    documents ||--|| files : "original bytes"
    documents ||--o{ exports : "one per target"
    documents ||--o{ field_edits : "reviewer corrections"
    documents ||--o{ llm_calls : "tokens, fields, ok"
    documents ||--o{ audit_log : "uploads, decisions, retries"
    documents {
        text id PK
        text sha256 UK "same file stored once"
        text status
        jsonb extraction "fields with value, confidence, source, page, box"
        jsonb data "schema-valid result, null until valid"
        jsonb reasons "why it needs a person"
        text duplicate_of
        int attempts
        timestamptz next_attempt_at
    }
    exports {
        bigint id PK
        text target "accounting | sheet"
        text status "pending | done | dead"
        int attempts
        text external_id "bill id or sheet row"
    }
    field_edits {
        text field
        text old_value
        text new_value
        numeric old_confidence
        text actor
    }
```

## Roles and privileges

| Role | Can | Cannot |
|---|---|---|
| `idp_owner` | own the `idp` schema, run migrations | is not used at runtime |
| `idp_app` | read, insert and update documents and exports; insert files, edits, LLM calls and audit entries | delete anything; update edits, LLM calls or the audit log; change the schema; read the `mocks` database |
| `acct_mock` | own the `acct` schema in `mocks` | connect to `idp` |

## Key decisions and trade-offs

- **Rules before the LLM, and the LLM must quote the page.** Rules are deterministic, free and cannot be prompt-injected; they cover the layouts a client actually receives once their labels are in the tables. The LLM handles the long tail, but its answers are only as trusted as the text supports. The cost: a new layout starts with lower automation until its labels are added (see the held-out row in the eval).
- **Confidence is earned by checks.** OCR confidence alone says little about whether a total is right; the arithmetic does. Fields confirmed by a passing check go to 0.98, fields in a failing check drop to 0.5, which is why the auto-approve threshold can be strict without sending everything to review.
- **PostgreSQL as the queue and outbox.** `SKIP LOCKED` gives exclusive claims across worker replicas, and the outbox row is written in the same transaction as the decision, so an approved document cannot miss its export. A broker would add a service without adding a guarantee at this scale.
- **Files in the database.** One backup covers everything and the app needs no shared volume. It does not scale to millions of pages; swap `files` for object storage then (one table, two methods).
- **Server-rendered UI without a build step.** Jinja templates, one CSS file and a small JavaScript file for drag-and-drop, polling and highlight linking. Every page works without JavaScript, and the strict CSP is easy to keep.
- **Tesseract, pinned.** Local OCR keeps documents on the machine and makes the eval reproducible (the Debian package versions are pinned in the Dockerfile). Cloud OCR (Document AI, Textract) reads photos better; it would plug in at `documents/reader.py`.
