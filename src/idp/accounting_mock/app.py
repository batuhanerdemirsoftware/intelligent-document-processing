"""The mock accounting system: `POST /api/v1/bills` with Bearer auth and an Idempotency-Key.

It behaves like the bills endpoint of a real accounting API: it checks the vendor and the
arithmetic, refuses a second bill for the same vendor invoice, and replays the stored answer
when a client retries with the same key. A read-only ledger page shows what was booked.
"""

from __future__ import annotations

import csv
import hmac
import threading
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text

from idp import __version__
from idp.accounting_mock.store import AccountingStore, DuplicateBillError, KeyReusedError
from idp.config import AccountingSettings, AppSettings
from idp.db.engine import make_engine
from idp.logging import configure_logging, get_logger
from idp.web import install_basics, templates

log = get_logger(__name__)
TEMPLATES = templates(Path(__file__).parent / "templates")
CENT = Decimal("0.01")


class Faults:
    """Fault injection for resilience tests: fail the next N API calls with a status."""

    def __init__(self) -> None:
        self.remaining = 0
        self.status = 503
        self._lock = threading.Lock()

    def take(self) -> int | None:
        """Return the status to fail this request with, or None."""
        with self._lock:
            if self.remaining <= 0:
                return None
            self.remaining -= 1
            return self.status


class LineIn(BaseModel):
    """One bill line."""

    description: str = Field(min_length=1, max_length=200)
    quantity: Decimal = Field(gt=0)
    unit_price: Decimal
    amount: Decimal


class BillIn(BaseModel):
    """A bill as the accounting system accepts it."""

    external_ref: str = Field(min_length=1, max_length=64)
    supplier_id: str | None = None
    supplier_name: str = Field(min_length=1, max_length=200)
    supplier_vat_id: str | None = None
    invoice_number: str = Field(min_length=1, max_length=64)
    issue_date: str
    due_date: str | None = None
    currency: Literal["EUR", "GBP", "USD"]
    net_amount: Decimal
    tax_amount: Decimal
    gross_amount: Decimal
    lines: list[LineIn] = Field(default_factory=list, max_length=200)

    @model_validator(mode="after")
    def _arithmetic(self) -> BillIn:
        if abs(self.net_amount + self.tax_amount - self.gross_amount) > CENT:
            raise ValueError("net_amount + tax_amount must equal gross_amount")
        if self.lines and abs(sum(li.amount for li in self.lines) - self.net_amount) > CENT:
            raise ValueError("the lines must add up to net_amount")
        return self


class FaultIn(BaseModel):
    """Fail the next `count` API calls with `status`."""

    count: int = Field(ge=0, le=100)
    status: int = Field(default=503, ge=400, le=599)


def load_vendors(path: Path) -> dict[str, str]:
    """Vendor ids and names (the same fictional master list the app matches against)."""
    with path.open(encoding="utf-8") as fh:
        return {r["supplier_id"]: r["name"] for r in csv.DictReader(fh)}


def create_app(
    settings: AccountingSettings | None = None, store: AccountingStore | None = None
) -> FastAPI:
    """Build the mock accounting app."""
    s = settings or AccountingSettings()
    configure_logging(s.log_level, s.log_format)
    st = store or AccountingStore(make_engine(s.database_url))
    vendors = load_vendors(AppSettings().supplier_master_csv)
    faults = Faults()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        st.init()
        yield

    app = FastAPI(
        title="Mock accounting system",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    install_basics(app)
    app.state.store = st
    app.state.faults = faults

    def bearer(authorization: Annotated[str, Header()] = "") -> None:
        token = s.api_token.get_secret_value()
        if not token or not hmac.compare_digest(authorization.encode(), f"Bearer {token}".encode()):
            raise HTTPException(status_code=401, detail="invalid token")

    @app.middleware("http")
    async def inject(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if request.url.path.startswith("/api/") and (status := faults.take()) is not None:
            return JSONResponse({"detail": "injected fault"}, status_code=status)
        return await call_next(request)

    @app.post("/api/v1/bills", dependencies=[Depends(bearer)], status_code=201)
    def create_bill(
        bill: BillIn,
        response: Response,
        idempotency_key: Annotated[str, Header(min_length=8, max_length=100)],
    ) -> dict[str, Any]:
        """Book a bill; the same key and body always gives the same bill."""
        if not bill.supplier_id or bill.supplier_id not in vendors:
            raise HTTPException(status_code=422, detail="unknown vendor: create it first")
        try:
            stored = st.create_bill(idempotency_key, bill.supplier_id, bill.model_dump(mode="json"))
        except KeyReusedError as exc:
            raise HTTPException(
                status_code=409, detail="Idempotency-Key reused with a different body"
            ) from exc
        except DuplicateBillError as exc:
            raise HTTPException(
                status_code=409, detail=f"invoice already booked as {exc.args[0]}"
            ) from exc
        response.status_code = 200 if stored.replayed else 201
        if stored.replayed:
            response.headers["Idempotent-Replayed"] = "true"
        log.info("bill.booked", bill=stored.body["id"], replayed=stored.replayed)
        return stored.body

    @app.get("/api/v1/bills", dependencies=[Depends(bearer)])
    def list_bills() -> dict[str, Any]:
        """Booked bills, newest first."""
        return {
            "results": [
                {"id": b["number"], "vendor_id": b["vendor_id"], **b["body"]} for b in st.recent()
            ]
        }

    @app.post("/__admin/faults", dependencies=[Depends(bearer)])
    def set_faults(body: FaultIn) -> dict[str, int]:
        """Fail the next N API calls (only when FAULT_INJECTION is on)."""
        if not s.fault_injection:
            raise HTTPException(status_code=404)
        faults.remaining, faults.status = body.count, body.status
        return {"remaining": faults.remaining, "status": faults.status}

    @app.get("/health")
    def health() -> JSONResponse:
        """Liveness plus a database round trip."""
        try:
            with st.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
        except Exception:
            return JSONResponse({"status": "degraded", "database": "down"}, status_code=503)
        return JSONResponse({"status": "ok", "database": "ok"})

    @app.get("/", response_class=HTMLResponse)
    def ledger(request: Request) -> HTMLResponse:
        """Read-only ledger of booked bills (the demo shows exports arriving here)."""
        rows = st.recent()
        return TEMPLATES.TemplateResponse(
            request, "ledger.html", {"bills": rows, "vendors": vendors}
        )

    return app
