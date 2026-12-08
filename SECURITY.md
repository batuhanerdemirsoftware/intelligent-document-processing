# Security

This is a portfolio project with synthetic data. The controls below are real and tested, but the deployment is a local demo: read "Known gaps" before using it with real documents.

## Reporting a vulnerability

Please open a private security advisory on the GitHub repository (Security → Report a vulnerability) instead of a public issue.

## Threat model

| Asset | Threat | Control | Tested in |
|---|---|---|---|
| Money (supplier payments) | a wrong amount or a duplicate invoice is booked without anyone looking | auto-approval only when every required field is ≥ 0.9 and every arithmetic, date, master-list and duplicate check passed; contracts always reviewed; approving over an open problem needs a tick and a reason; the accounting call is idempotent per document | `test_pipeline.py`, `test_web.py`, eval "auto-approved but wrong" = 0 |
| Data integrity | prompt injection in a document makes the LLM return invented values | document fenced as data (fake fences stripped), strict JSON keys, every value must be found in the document text or it is kept at 0.3 confidence and flagged, the LLM never fills a field the rules read with confidence | `test_pipeline.py` (ungrounded, invalid answers, fences) |
| Document contents | sent to a third-party LLM | mock LLM by default; Gemini only when configured, only the fields that are missing are asked, a daily token budget; logs keep token counts and field names, never text. Use only synthetic or consented documents with free tiers | `test_pipeline.py`, `test_worker.py` (budget) |
| The worker | malicious files (decompression bombs, huge or encrypted PDFs, polyglots) | type detected by content; 20 MB, 20 pages and 60 M pixels per page (checked before a PDF page is rendered, since pdfium has no limit of its own); encrypted, unrenderable or oversized files fail permanently; other parsing errors are retried up to 5 times and then fail; a document that crashes the worker is marked failed after its attempts instead of looping; OCR runs with one thread per worker; containers are read-only without capabilities | `test_reader.py`, `test_worker.py`, `test_failure_paths.py` |
| Exports | double booking on retries; formulas executed in the client's spreadsheet | outbox row per target, `Idempotency-Key` = document id, sheet adapters skip known document ids; cells starting with `= + - @` are quoted | `test_exports.py`, `test_accounting_mock.py`, `test_worker.py` |
| Review UI | password guessing, CSRF, XSS, clickjacking | constant-time login, 5 failures per 5 minutes per client, fresh session on login, CSRF token on every form, `SameSite=Strict` cookie, CSP without inline script or style, `X-Frame-Options: DENY`, auto-escaped templates | `test_web.py` |
| Upload API | unauthenticated uploads, flooding | Bearer token (constant-time compare), body limits per route, identical files stored once | `test_web.py`, e2e |
| Database | one compromised service alters history or reads another's data | `idp_app` cannot delete or alter the schema, edits / LLM calls / audit log are append-only for it; the accounting mock has its own role and database; the database network is internal | `test_store_and_roles.py` |
| Credentials | tokens in git or logs | `.env` is git-ignored (only `.env.example` with placeholders is committed); gitleaks in pre-commit and CI; logs redact keys, tokens, passwords and URL credentials; the Google service-account key is mounted read-only from `./secrets` (git-ignored) | CI `security` job, `test_llm_and_cli.py` |

## Known gaps (accepted for a demo, required for production)

- **TLS.** Put the app behind a reverse proxy with HTTPS and set `SECURE_COOKIE=true`.
- **One shared reviewer account** from `.env`, without roles, 2FA or per-user audit beyond the user name. The login throttle (5 failures per client address and user name per 5 minutes) is in memory and per process; behind a proxy every client shares one address, so put rate limiting in the proxy too.
- **Malware scanning** of uploads is not done; files are only parsed, never executed or served inline (the original is offered as a download with `Content-Disposition: attachment`).
- **Retention.** Files and extractions are kept until deleted by hand; add a retention job for real documents.
- **The capture image** (Playwright, used only to make screenshots) pins exact versions but is not hash-locked or covered by pip-audit.
