from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from openpyxl import load_workbook

from idp.export.accounting import AccountingClient
from idp.export.errors import ExportError, PermanentExportError
from idp.export.rows import row, safe_cell
from idp.export.sheets import FileSheets, GoogleSheets

INVOICE = {
    "invoice_number": "INV-1",
    "supplier_name": "Kessler Druck GmbH",
    "supplier_vat_id": "DE1",
    "issue_date": "2026-07-05",
    "due_date": None,
    "currency": "EUR",
    "subtotal": "100.00",
    "tax_rate": "19",
    "tax_amount": "19.00",
    "total": "119.00",
    "line_items": [
        {"description": "Flyer", "quantity": "1", "unit_price": "100.00", "amount": "100.00"}
    ],
}


@pytest.mark.parametrize("value", ['=HYPERLINK("x")', "+1", "-2", "@SUM(A1)"])
def test_formula_like_cells_are_quoted(value: str) -> None:
    assert safe_cell(value) == "'" + value


def test_row_order_and_line_count() -> None:
    r = row("invoice", "doc_1", INVOICE, "reviewer")
    assert r[0] == "doc_1" and r[-1] == "reviewer"
    assert "1" in r  # line item count


def test_file_sheets_are_idempotent(tmp_path: Path) -> None:
    sheets = FileSheets(tmp_path / "out")
    r = row("invoice", "doc_1", INVOICE, "auto")
    ref = sheets.append("invoice", r)
    sheets.append("invoice", r)  # a retried export
    sheets.append("receipt", row("receipt", "doc_2", {"merchant_name": "=cmd"}, "auto"))
    assert ref == "invoices.csv#doc_1"
    with (tmp_path / "out" / "invoices.csv").open(encoding="utf-8") as fh:
        rows = list(csv.reader(fh))
    assert len(rows) == 2 and rows[0][0] == "document_id"
    wb = load_workbook(tmp_path / "out" / "documents.xlsx")
    assert wb.sheetnames == ["Invoices", "Receipts"]
    assert wb["Invoices"].max_row == 2
    assert wb["Receipts"]["B2"].value == "'=cmd"


def test_file_sheets_disk_error_is_retryable(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x")
    with pytest.raises(ExportError) as err:
        FileSheets(blocker / "sub").append("invoice", row("invoice", "d", INVOICE, "a"))
    assert not isinstance(err.value, PermanentExportError)


def _accounting(handler: Any) -> AccountingClient:
    return AccountingClient(
        "http://acct", "tok", httpx.Client(transport=httpx.MockTransport(handler))
    )


def test_accounting_posts_with_idempotency_key() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201, json={"id": "BILL-00001"})

    assert _accounting(handler).post_bill("doc_1", "SUP-001", INVOICE) == "BILL-00001"
    req = seen[0]
    assert req.headers["Idempotency-Key"] == "doc_1"
    assert req.headers["Authorization"] == "Bearer tok"
    body = json.loads(req.content)
    assert body["gross_amount"] == "119.00" and len(body["lines"]) == 1


@pytest.mark.parametrize(
    ("response", "permanent"),
    [
        (httpx.Response(503), False),
        (httpx.Response(429), False),
        (httpx.Response(422, json={"detail": "unknown vendor"}), True),
        (httpx.Response(409, text="not json"), True),
    ],
)
def test_accounting_errors(response: httpx.Response, permanent: bool) -> None:
    with pytest.raises(ExportError) as err:
        _accounting(lambda r: response).post_bill("doc_1", "SUP-001", INVOICE)
    assert isinstance(err.value, PermanentExportError) is permanent


def test_accounting_network_error_is_retryable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    with pytest.raises(ExportError) as err:
        _accounting(handler).post_bill("doc_1", None, INVOICE)
    assert not isinstance(err.value, PermanentExportError)


@pytest.fixture
def service_account(tmp_path: Path) -> Path:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    path = tmp_path / "sa.json"
    path.write_text(
        json.dumps(
            {
                "type": "service_account",
                "client_email": "idp@test-project.iam.example",
                "private_key": pem,
                "private_key_id": "k1",
                "token_uri": "https://oauth2.example/token",
            }
        )
    )
    return path


class FakeGoogle:
    """Token endpoint plus a values API with one sheet."""

    def __init__(self) -> None:
        self.values: dict[str, list[list[str]]] = {}
        self.calls: list[str] = []
        self.fail_with: int | None = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(f"{request.method} {request.url.path}")
        if request.url.host == "oauth2.googleapis.com":
            assert b"jwt-bearer" in request.content
            return httpx.Response(200, json={"access_token": "ya29.test", "expires_in": 3600})
        assert request.headers["Authorization"] == "Bearer ya29.test"
        if self.fail_with:
            return httpx.Response(self.fail_with)
        title = request.url.path.split("/values/")[1].split("!")[0]
        if request.method == "GET":
            return httpx.Response(200, json={"values": self.values.get(title, [])})
        self.values.setdefault(title, []).extend(json.loads(request.content)["values"])
        return httpx.Response(200, json={})


def test_google_sheets_append_is_idempotent(service_account: Path) -> None:
    fake = FakeGoogle()
    sheets = GoogleSheets(
        "sheet1", service_account, client=httpx.Client(transport=httpx.MockTransport(fake))
    )
    r = row("invoice", "doc_1", INVOICE, "auto")
    assert sheets.append("invoice", r) == "Invoices#doc_1"
    sheets.append("invoice", r)
    assert len(fake.values["Invoices"]) == 2  # header + one row
    assert sum("token" in c for c in fake.calls) == 1  # token cached


@pytest.mark.parametrize(("status", "permanent"), [(429, False), (503, False), (403, True)])
def test_google_sheets_errors(service_account: Path, status: int, permanent: bool) -> None:
    fake = FakeGoogle()
    fake.fail_with = status
    sheets = GoogleSheets(
        "sheet1", service_account, client=httpx.Client(transport=httpx.MockTransport(fake))
    )
    with pytest.raises(ExportError) as err:
        sheets.append("invoice", row("invoice", "d", INVOICE, "a"))
    assert isinstance(err.value, PermanentExportError) is permanent


def test_google_sheets_needs_a_sheet_id(service_account: Path) -> None:
    with pytest.raises(PermanentExportError):
        GoogleSheets("", service_account)


def test_google_sheets_network_error(service_account: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    sheets = GoogleSheets(
        "s", service_account, client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    with pytest.raises(ExportError):
        sheets.append("invoice", row("invoice", "d", INVOICE, "a"))


def test_file_sheets_corrupt_workbook_is_permanent(tmp_path: Path) -> None:
    (tmp_path / "documents.xlsx").write_bytes(b"not a zip file")
    with pytest.raises(PermanentExportError, match="unreadable"):
        FileSheets(tmp_path).append("invoice", row("invoice", "doc_1", INVOICE, "auto"))


def test_file_sheets_concurrent_appends_lose_no_row(tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor

    sheets = FileSheets(tmp_path)
    ids = [f"doc_{i}" for i in range(12)]
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(lambda d: sheets.append("invoice", row("invoice", d, INVOICE, "auto")), ids))
    ws = load_workbook(tmp_path / "documents.xlsx")["Invoices"]
    assert sorted(c.value for c in ws["A"][1:]) == sorted(ids)
