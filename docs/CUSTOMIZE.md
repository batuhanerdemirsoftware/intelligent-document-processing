# Customizing and switching to real services

Everything below is a setting in `.env`. After a change, run `docker compose up -d` (the services read their settings on start).

## Gemini instead of the mock LLM

1. Create an API key in Google AI Studio.
2. In `.env`: `LLM_PROVIDER=gemini`, `GEMINI_API_KEY=…`, optionally `GEMINI_MODEL` and `LLM_DAILY_TOKEN_BUDGET` (tokens per day; `0` = no cap).
3. Only the fields the rules could not read are sent, as plain text between `<document>` tags. On the free tier Google may use the content to improve its products: send only synthetic documents or documents you are allowed to share. `LLM_PROVIDER=none` turns the LLM step off (rules only).

## Google Sheets instead of CSV + XLSX files

1. In Google Cloud: create a service account, enable the Google Sheets API, create a JSON key.
2. Create a spreadsheet with three tabs named `Invoices`, `Receipts`, `Contracts`, and share it with the service account's e-mail address as Editor.
3. Put the key at `./secrets/google-service-account.json` (git-ignored, mounted read-only into the worker).
4. In `.env`: `SHEET_BACKEND=google`, `GOOGLE_SHEET_ID=` the id from the sheet's URL.

The header row is written on the first append; column A holds the document id, and a document already in the sheet is never appended again.

## Your accounting system

The worker posts approved invoices to `POST {ACCOUNTING_BASE_URL}/api/v1/bills` with `Authorization: Bearer {ACCOUNTING_API_TOKEN}` and `Idempotency-Key: <document id>`; the body is in `src/idp/export/accounting.py`. To book into Xero, QuickBooks, DATEV or an ERP, either put a small translating service at that URL or replace `AccountingClient.post_bill` (one method). Map the error responses the same way: 429 and 5xx are retried, other 4xx are parked for a person.

## Your suppliers, buyer and threshold

- `data/suppliers.csv`: the master list (id, name, VAT ID, IBAN, country, currency, language, category). The accounting mock accepts these ids as vendors.
- `BUYER_NAME`: your company as printed on incoming invoices; it is never taken as the supplier.
- `AUTO_APPROVE_THRESHOLD`: 0.9 by default. Raise it to send more to review; the eval (`make eval`) shows the effect on "auto-approved but wrong".

## A new supplier layout

When a supplier's documents keep landing in review with the same fields missing, add their labels to the tables in `src/idp/extraction/invoice.py` (`LABELS`, per field, any language), add a generated example of the layout to `src/idp/synth/`, and run `make eval`: the eval must not show any auto-approved-but-wrong documents.
