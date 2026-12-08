"""Client for the accounting system's bills API (the bundled mock implements the same API)."""

from __future__ import annotations

import contextlib
from typing import Any

import httpx

from idp.export.errors import ExportError, PermanentExportError


class AccountingClient:
    """POST /api/v1/bills with an Idempotency-Key, so a retry can never book a bill twice."""

    def __init__(self, base_url: str, token: str, client: httpx.Client | None = None) -> None:
        self.base = base_url.rstrip("/")
        self.token = token
        self.client = client or httpx.Client(timeout=15)

    def post_bill(self, doc_id: str, supplier_id: str | None, data: dict[str, Any]) -> str:
        """Book an approved invoice; returns the accounting system's bill id."""
        payload = {
            "external_ref": doc_id,
            "supplier_id": supplier_id,
            "supplier_name": data["supplier_name"],
            "supplier_vat_id": data.get("supplier_vat_id"),
            "invoice_number": data["invoice_number"],
            "issue_date": data["issue_date"],
            "due_date": data.get("due_date"),
            "currency": data["currency"],
            "net_amount": data["subtotal"],
            "tax_amount": data["tax_amount"],
            "gross_amount": data["total"],
            "lines": [
                {
                    "description": li["description"],
                    "quantity": li["quantity"],
                    "unit_price": li["unit_price"],
                    "amount": li["amount"],
                }
                for li in data.get("line_items") or []
            ],
        }
        try:
            response = self.client.post(
                f"{self.base}/api/v1/bills",
                json=payload,
                headers={"Authorization": f"Bearer {self.token}", "Idempotency-Key": doc_id},
            )
        except httpx.HTTPError as exc:
            raise ExportError(f"accounting: {type(exc).__name__}") from exc
        if response.status_code in (200, 201):
            return str(response.json()["id"])
        if response.status_code == 429 or response.status_code >= 500:
            raise ExportError(f"accounting HTTP {response.status_code}")
        detail = ""
        with contextlib.suppress(ValueError):
            detail = str(response.json().get("detail", ""))[:200]
        raise PermanentExportError(f"accounting HTTP {response.status_code} {detail}".strip())
