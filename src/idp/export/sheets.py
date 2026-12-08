"""Spreadsheet export: Google Sheets through its REST API, or local CSV + XLSX files.

Both backends are idempotent: column A holds the document id and a row is appended only if
that id is not in the sheet yet, so a retried export never writes a second row.
"""

from __future__ import annotations

import csv
import fcntl
import json
import time
from pathlib import Path
from typing import Protocol
from zipfile import BadZipFile

import httpx
from openpyxl import Workbook, load_workbook

from idp.export.errors import ExportError, PermanentExportError
from idp.export.rows import COLUMNS, SHEETS


class SheetBackend(Protocol):
    """Somewhere rows can be appended."""

    name: str

    def append(self, doc_type: str, row: list[str]) -> str:
        """Append the row unless its document id is present; return a reference to it."""
        ...


class FileSheets:
    """Offline stand-in: `<type>.csv` plus one `documents.xlsx` workbook with a sheet per type."""

    name = "file"

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def append(self, doc_type: str, row: list[str]) -> str:
        """Append to the CSV and the workbook (both skip a document id that is present)."""
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            # several workers share the folder: one writer at a time (read-modify-write below)
            with (self.folder / ".lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                return self._append(doc_type, row)
        except OSError as exc:
            raise ExportError(f"cannot write the export files: {exc.strerror}") from exc
        except (BadZipFile, KeyError, ValueError) as exc:  # corrupt or foreign documents.xlsx
            raise PermanentExportError(
                f"documents.xlsx is unreadable ({type(exc).__name__})"
            ) from exc

    def _append(self, doc_type: str, row: list[str]) -> str:
        csv_path = self.folder / f"{SHEETS[doc_type].lower()}.csv"
        existing: set[str] = set()
        if csv_path.exists():
            with csv_path.open(encoding="utf-8", newline="") as fh:
                existing = {r[0] for r in csv.reader(fh) if r}
        if row[0] not in existing:
            new = not csv_path.exists()
            with csv_path.open("a", encoding="utf-8", newline="") as fh:
                writer = csv.writer(fh)
                if new:
                    writer.writerow(COLUMNS[doc_type])
                writer.writerow(row)
        self._xlsx(doc_type, row)
        return f"{csv_path.name}#{row[0]}"

    def _xlsx(self, doc_type: str, row: list[str]) -> None:
        path = self.folder / "documents.xlsx"
        wb = load_workbook(path) if path.exists() else Workbook()
        if "Sheet" in wb.sheetnames and len(wb.sheetnames) == 1:
            wb.remove(wb["Sheet"])
        title = SHEETS[doc_type]
        if title in wb.sheetnames:
            ws = wb[title]
        else:
            ws = wb.create_sheet(title)
            ws.append(COLUMNS[doc_type])
        if row[0] not in {c.value for c in ws["A"]}:
            ws.append(row)
        tmp = path.with_suffix(".tmp")
        wb.save(tmp)
        tmp.replace(path)


class GoogleSheets:
    """Google Sheets API v4 with a service account (scope: spreadsheets only)."""

    name = "google"
    SCOPE = "https://www.googleapis.com/auth/spreadsheets"
    TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105 - an endpoint, not a secret

    def __init__(
        self,
        sheet_id: str,
        service_account_file: Path,
        base_url: str = "https://sheets.googleapis.com/v4",
        client: httpx.Client | None = None,
    ) -> None:
        if not sheet_id:
            raise PermanentExportError("GOOGLE_SHEET_ID is not set")
        self.sheet_id = sheet_id
        self.account = json.loads(service_account_file.read_text(encoding="utf-8"))
        self.base = base_url.rstrip("/")
        self.client = client or httpx.Client(timeout=20)
        self._token: tuple[str, float] | None = None

    def _access_token(self) -> str:
        if self._token and self._token[1] > time.time() + 60:
            return self._token[0]
        from google.auth import crypt, jwt

        signer = crypt.RSASigner.from_service_account_info(self.account)  # type: ignore[no-untyped-call]
        issued = int(time.time())
        assertion = jwt.encode(  # type: ignore[no-untyped-call]
            signer,
            {
                "iss": self.account["client_email"],
                "scope": self.SCOPE,
                "aud": self.TOKEN_URL,
                "iat": issued,
                "exp": issued + 3600,
            },
        )
        response = self._call(
            "POST",
            self.TOKEN_URL,
            data={
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                "assertion": assertion.decode() if isinstance(assertion, bytes) else assertion,
            },
            auth=False,
        )
        body = response.json()
        self._token = (body["access_token"], issued + int(body.get("expires_in", 3600)))
        return self._token[0]

    def _call(self, method: str, url: str, auth: bool = True, **kw: object) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self._access_token()}"} if auth else {}
        try:
            response = self.client.request(method, url, headers=headers, **kw)  # type: ignore[arg-type]
        except httpx.HTTPError as exc:
            raise ExportError(f"google sheets: {type(exc).__name__}") from exc
        if response.status_code == 429 or response.status_code >= 500:
            raise ExportError(f"google sheets HTTP {response.status_code}")
        if response.status_code >= 400:
            raise PermanentExportError(f"google sheets HTTP {response.status_code}")
        return response

    def append(self, doc_type: str, row: list[str]) -> str:
        """Append unless column A already has this document id."""
        title = SHEETS[doc_type]
        ids = self._call(
            "GET", f"{self.base}/spreadsheets/{self.sheet_id}/values/{title}!A:A"
        ).json()
        if any(r and r[0] == row[0] for r in ids.get("values", [])):
            return f"{title}#{row[0]}"
        values = [row] if ids.get("values") else [COLUMNS[doc_type], row]
        self._call(
            "POST",
            f"{self.base}/spreadsheets/{self.sheet_id}/values/{title}!A1:append",
            params={"valueInputOption": "RAW", "insertDataOption": "INSERT_ROWS"},
            json={"values": values},
        )
        return f"{title}#{row[0]}"
