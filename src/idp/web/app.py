"""The review app: upload, queue, side-by-side review, exports, and the machine API."""

from __future__ import annotations

import hmac
import secrets
import threading
import time
from collections import OrderedDict, deque
from functools import partial
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

from idp import __version__
from idp.config import AppSettings
from idp.db.engine import make_engine
from idp.db.store import Store
from idp.documents.reader import MAX_BYTES, RejectedError, Upload, check, render_page
from idp.logging import configure_logging, get_logger
from idp.pipeline import REQUIRED, Policy, label_of, revalidate
from idp.review import EDITABLE, EditError, apply_edit, from_json
from idp.validation.suppliers import SupplierMaster
from idp.web import install_basics, templates

log = get_logger(__name__)
TEMPLATES = templates(Path(__file__).parent / "templates")
MAX_FILES = 20
STATUS = {
    "queued": ("Reading", "busy"),
    "processing": ("Reading", "busy"),
    "needs_review": ("To check", "check"),
    "auto_approved": ("Auto-approved", "ok"),
    "approved": ("Approved", "ok"),
    "exported": ("Exported", "done"),
    "rejected": ("Rejected", "muted"),
    "failed": ("Failed", "bad"),
}
TABS = (
    ("review", "To check"),
    ("done", "Approved"),
    ("exported", "Exported"),
    ("failed", "Failed"),
    ("all", "All"),
)
SOURCE = {
    "rule": "layout rule",
    "llm": "LLM",
    "master": "master list",
    "human": "you",
    "derived": "calculated",
}


class LoginThrottle:
    """At most 5 failed logins per client and username per 5 minutes (in memory).

    Keyed on the pair, so behind a proxy that hides client addresses a guesser locks out
    only the username they guess, not every reviewer. Old entries are dropped.
    """

    MAX_KEYS = 10_000

    def __init__(self, limit: int = 5, window: float = 300.0) -> None:
        self.limit, self.window = limit, window
        self._fails: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def blocked(self, key: str) -> bool:
        """Tell whether this client has used up its attempts."""
        with self._lock:
            q = self._fails.setdefault(key, deque())
            while q and q[0] < time.monotonic() - self.window:
                q.popleft()
            return len(q) >= self.limit

    def fail(self, key: str) -> None:
        """Record a failed attempt."""
        with self._lock:
            if len(self._fails) >= self.MAX_KEYS:
                cutoff = time.monotonic() - self.window
                self._fails = {k: q for k, q in self._fails.items() if q and q[-1] >= cutoff}
            self._fails.setdefault(key, deque()).append(time.monotonic())


class PageCache:
    """Rendered page images, least recently used out (rendering a PDF page takes ~100 ms)."""

    def __init__(self, size: int = 64) -> None:
        self.size = size
        self._data: OrderedDict[tuple[str, int], bytes] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: tuple[str, int]) -> bytes | None:
        """Return a cached image."""
        with self._lock:
            if key in self._data:
                self._data.move_to_end(key)
                return self._data[key]
        return None

    def put(self, key: tuple[str, int], value: bytes) -> None:
        """Cache an image."""
        with self._lock:
            self._data[key] = value
            self._data.move_to_end(key)
            while len(self._data) > self.size:
                self._data.popitem(last=False)


class LoginRequiredError(Exception):
    """Raised by `user`; turned into a redirect to /login."""


def user(request: Request) -> str:
    """Return the logged-in reviewer, or redirect to the login page."""
    name = request.session.get("user")
    if not name:
        raise LoginRequiredError
    return str(name)


User = Annotated[str, Depends(user)]


def csrf_token(request: Request) -> str:
    """Per-session token that every form posts back."""
    token = request.session.get("csrf")
    if not token:
        token = secrets.token_urlsafe(24)
        request.session["csrf"] = token
    return str(token)


def check_csrf(request: Request, token: str) -> None:
    """Reject a form post without the session's token."""
    if not hmac.compare_digest(token.encode(), str(request.session.get("csrf", "")).encode()):
        raise HTTPException(status_code=403, detail="This form has expired. Reload the page.")


def flash(request: Request, kind: str, message: str) -> None:
    """Queue a one-time message for the next page."""
    request.session.setdefault("flash", []).append([kind, message])


def conf_level(confidence: float, threshold: float) -> str:
    """Bucket a confidence for display."""
    if confidence >= threshold:
        return "high"
    return "mid" if confidence >= 0.6 else "low"


def create_app(settings: AppSettings | None = None, store: Store | None = None) -> FastAPI:
    """Build the review app."""
    s = settings or AppSettings()
    configure_logging(s.log_level, s.log_format)
    if not s.session_secret.get_secret_value():
        raise RuntimeError("SESSION_SECRET is not set (see .env.example)")
    st = store or Store(make_engine(s.database_url))
    master = SupplierMaster.from_csv(s.supplier_master_csv)
    policy = Policy(threshold=s.auto_approve_threshold)
    throttle = LoginThrottle()
    pages = PageCache()

    app = FastAPI(
        title="Document review",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    install_basics(
        app, large_bodies={"/upload": MAX_BYTES * 3, "/api/v1/documents": MAX_BYTES + 65536}
    )
    app.add_middleware(
        SessionMiddleware,
        secret_key=s.session_secret.get_secret_value(),
        session_cookie="idp_session",
        same_site="strict",
        https_only=s.secure_cookie,
        max_age=8 * 3600,
    )
    app.state.store = st

    def render(request: Request, name: str, status_code: int = 200, **context: Any) -> HTMLResponse:
        return TEMPLATES.TemplateResponse(
            request,
            name,
            {
                "csrf": csrf_token(request),
                "user": request.session.get("user"),
                "flashes": request.session.pop("flash", []),
                "status_map": STATUS,
                "counts": context.pop("counts", None) or st.counts(),
                **context,
            },
            status_code=status_code,
        )

    @app.exception_handler(LoginRequiredError)
    async def _login(request: Request, _: LoginRequiredError) -> Response:
        if request.url.path.startswith(("/ui/", "/documents/")) and request.url.path.endswith(
            (".json", ".png")
        ):
            return JSONResponse({"detail": "login required"}, status_code=401)
        return RedirectResponse("/login", status_code=303)

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException) -> Response:
        if request.url.path.startswith("/api/") or "text/html" not in request.headers.get(
            "accept", ""
        ):
            return JSONResponse(
                {"detail": exc.detail},
                status_code=exc.status_code,
                headers=getattr(exc, "headers", None),
            )
        return TEMPLATES.TemplateResponse(
            request,
            "error.html",
            {
                "status": exc.status_code,
                "detail": exc.detail,
                "user": request.session.get("user"),
                "csrf": csrf_token(request),
                "flashes": [],
                "counts": None,
                "status_map": STATUS,
            },
            status_code=exc.status_code,
        )

    # ------------------------------------------------------------------ health
    @app.get("/health")
    def health() -> JSONResponse:
        """Liveness plus a database round trip; queue sizes for monitoring."""
        try:
            counts = st.counts()
        except Exception:
            return JSONResponse({"status": "degraded", "database": "down"}, status_code=503)
        return JSONResponse(
            {
                "status": "ok",
                "database": "ok",
                "version": __version__,
                "llm": s.llm_provider,
                "queue": counts,
            }
        )

    # ------------------------------------------------------------------ login
    @app.get("/login", response_class=HTMLResponse)
    def login_page(request: Request) -> HTMLResponse:
        """Show the login form."""
        return render(request, "login.html", counts={}, error=None)

    @app.post("/login", response_model=None)
    def login(
        request: Request,
        username: Annotated[str, Form(max_length=100)],
        password: Annotated[str, Form(max_length=200)],
        csrf: Annotated[str, Form()],
    ) -> Response:
        """Check credentials in constant time; throttle repeated failures."""
        check_csrf(request, csrf)
        client = request.client.host if request.client else "unknown"
        client = f"{client}|{username.casefold()}"
        expected = s.reviewer_password.get_secret_value()
        if throttle.blocked(client):
            error = "Too many attempts. Wait a few minutes."
        elif (
            expected
            and hmac.compare_digest(username.encode(), s.reviewer_username.encode())
            and hmac.compare_digest(password.encode(), expected.encode())
        ):
            request.session.clear()
            request.session["user"] = username
            st.audit("reviewer.login", username)
            return RedirectResponse("/", status_code=303)
        else:
            throttle.fail(client)
            error = "Wrong username or password."
        return render(request, "login.html", status_code=401, counts={}, error=error)

    @app.post("/logout")
    def logout(request: Request, csrf: Annotated[str, Form()]) -> RedirectResponse:
        """End the session."""
        check_csrf(request, csrf)
        request.session.clear()
        return RedirectResponse("/login", status_code=303)

    # ------------------------------------------------------------------ queue
    @app.get("/", response_class=HTMLResponse)
    def queue(request: Request, who: User, tab: str = "review") -> HTMLResponse:
        """Documents by state; the default tab is what needs a person."""
        if tab not in dict(TABS):
            tab = "review"
        rows = st.recent(None if tab == "all" else tab)
        reading = st.recent("processing") + st.recent("queued") if tab == "review" else []
        return render(request, "queue.html", tab=tab, tabs=TABS, rows=rows, reading=reading)

    @app.get("/ui/status.json")
    def status(who: User) -> dict[str, Any]:
        """Return queue counts; the queue page polls this while documents are read."""
        counts = st.counts()
        return {"counts": counts, "reading": counts.get("queued", 0) + counts.get("processing", 0)}

    @app.post("/upload")
    async def upload(
        request: Request,
        who: User,
        files: Annotated[list[UploadFile], File()],
        csrf: Annotated[str, Form()],
    ) -> RedirectResponse:
        """Accept up to 20 files; each is checked by content and stored once."""
        check_csrf(request, csrf)
        added, known, refused = 0, 0, []
        for f in files[:MAX_FILES]:
            data = await f.read(MAX_BYTES + 1)
            name = (f.filename or "upload").rsplit("/", 1)[-1][:120]
            try:
                up = check(data)
            except RejectedError as exc:
                refused.append(f"{name}: {exc}")
                continue
            _, new = st.add(up, name, who)
            added += new
            known += not new
        if len(files) > MAX_FILES:
            refused.append(f"only the first {MAX_FILES} files were taken")
        if added:
            flash(request, "ok", f"{added} document{'s' * (added != 1)} added. Reading them now.")
        if known:
            flash(
                request,
                "info",
                f"{known} file{'s' * (known != 1)} had been uploaded before "
                "(same content), skipped.",
            )
        for r in refused:
            flash(request, "bad", r)
        return RedirectResponse("/", status_code=303)

    # ------------------------------------------------------------------ review
    def _doc(doc_id: str) -> dict[str, Any]:
        doc = st.get(doc_id)
        if doc is None:
            raise HTTPException(status_code=404, detail="No such document.")
        return doc

    @app.get("/documents/{doc_id}", response_class=HTMLResponse)
    def review(request: Request, who: User, doc_id: str) -> HTMLResponse:
        """Document on the left, fields on the right."""
        doc = _doc(doc_id)
        ex = doc.get("extraction") or {}
        fields = ex.get("fields", {})
        issues = ex.get("issues", [])
        flagged: dict[str, list[dict[str, Any]]] = {}
        for issue in issues:
            for f in issue.get("fields", []):
                flagged.setdefault(f, []).append(issue)
        order = EDITABLE.get(doc.get("doc_type") or "", [])
        required = set(REQUIRED.get(doc.get("doc_type") or "", []))
        rows = []
        for name in order:
            f = fields.get(name) or {
                "value": None,
                "confidence": 0.0,
                "source": None,
                "page": None,
                "box": None,
                "raw": "",
            }
            level = conf_level(float(f["confidence"]), s.auto_approve_threshold)
            needs = name in flagged or (level != "high" and (name in required or f["value"]))
            rows.append(
                {
                    "name": name,
                    "label": label_of(name),
                    **f,
                    "level": level,
                    "issues": flagged.get(name, []),
                    "needs": needs,
                    "required": name in required,
                    "source_label": SOURCE.get(f["source"], ""),
                }
            )
        items = []
        for i, it in enumerate(ex.get("items", [])):
            low = min(float(c["confidence"]) for c in it.values())
            items.append(
                {"index": i, "cells": it, "level": conf_level(low, s.auto_approve_threshold)}
            )
        page_meta = ex.get("pages", [])
        page_count = len(page_meta) or (doc.get("pages") or 0)
        heights = [round(1000 * float(m.get("ratio", 1.414))) for m in page_meta] or [
            1414
        ] * page_count
        boxes = [
            {"name": r["name"], "page": r["page"], "box": r["box"], "level": r["level"]}
            for r in rows
            if r.get("box") and r.get("page")
        ] + [
            {
                "name": f"items.{it['index']}",
                "page": c["page"],
                "box": c["box"],
                "level": it["level"],
            }
            for it in items
            for c in [it["cells"]["description"]]
            if c.get("box") and c.get("page")
        ]
        errors = [i for i in issues if i["severity"] == "error"]
        return render(
            request,
            "document.html",
            doc=doc,
            rows=rows,
            items=items,
            issues=issues,
            errors=errors,
            page_count=page_count,
            boxes=boxes,
            heights=heights,
            edits=st.edits(doc_id),
            exports=st.exports_of(doc_id),
            editable=doc["status"] == "needs_review",
            check_count=sum(1 for r in rows if r["needs"]),
            threshold=s.auto_approve_threshold,
        )

    @app.get("/documents/{doc_id}/pages/{number}.png")
    def page_image(who: User, doc_id: str, number: int) -> Response:
        """One rendered page (rotated like the OCR saw it, so highlight boxes line up)."""
        doc = _doc(doc_id)
        cached = pages.get((doc_id, number))
        if cached is None:
            data = st.file(doc_id)
            if data is None:
                raise HTTPException(status_code=404)
            meta = (doc.get("extraction") or {}).get("pages") or []
            angle = meta[number - 1]["angle"] if 0 < number <= len(meta) else 0.0
            try:
                cached = render_page(Upload(data, doc["media_type"], doc["sha256"]), number, angle)
            except RejectedError as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from exc
            pages.put((doc_id, number), cached)
        return Response(
            cached, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"}
        )

    @app.get("/documents/{doc_id}/original")
    def original(who: User, doc_id: str) -> Response:
        """Download the stored file as uploaded."""
        doc = _doc(doc_id)
        data = st.file(doc_id) or b""
        safe = "".join(c if c.isalnum() or c in "._-" else "_" for c in doc["filename"])
        return Response(
            data,
            media_type=doc["media_type"],
            headers={"Content-Disposition": f'attachment; filename="{safe}"'},
        )

    @app.post("/documents/{doc_id}/fields")
    def edit_field(
        request: Request,
        who: User,
        doc_id: str,
        name: Annotated[str, Form(max_length=40)],
        value: Annotated[str, Form(max_length=500)],
        csrf: Annotated[str, Form()],
    ) -> RedirectResponse:
        """Correct one field; every check runs again with the corrected value."""
        check_csrf(request, csrf)
        doc = _doc(doc_id)
        anchor = "-".join(name.split(".")[:3])  # f-<field> or f-items-<n>-<cell>
        back = RedirectResponse(f"/documents/{doc_id}#f-{anchor}", status_code=303)
        if doc["status"] != "needs_review" or not doc.get("extraction"):
            flash(request, "bad", "This document is no longer under review.")
            return back
        ex = from_json(doc["extraction"])
        try:
            old, new, old_conf = apply_edit(ex, name, value)
        except EditError as exc:
            flash(request, "bad", f"{label_of(name)}: {exc}.")
            return back
        data, _decision, reasons = revalidate(
            ex, master=master, duplicate_of=partial(st.duplicate_of, doc_id), policy=policy
        )
        stored = ex.to_json() | {"pages": doc["extraction"].get("pages", [])}
        if st.save_edit(doc_id, stored, name, old, new, old_conf, who, reasons, data):
            flash(request, "ok", f"Saved {label_of(name).lower()}. Checks ran again.")
        else:
            flash(request, "bad", "Someone else decided this document in the meantime.")
        return back

    @app.post("/documents/{doc_id}/decision")
    def decide(
        request: Request,
        who: User,
        doc_id: str,
        action: Annotated[str, Form(pattern="^(approve|reject)$")],
        csrf: Annotated[str, Form()],
        note: Annotated[str, Form(max_length=500)] = "",
        override: Annotated[bool, Form()] = False,
    ) -> RedirectResponse:
        """Approve (exports follow) or reject; approving over open problems needs a tick."""
        check_csrf(request, csrf)
        doc = _doc(doc_id)
        ex = doc.get("extraction") or {}
        errors = [i for i in ex.get("issues", []) if i["severity"] == "error"]
        if action == "approve":
            if doc.get("data") is None:
                flash(request, "bad", "Fill in the required fields before approving.")
                return RedirectResponse(f"/documents/{doc_id}", status_code=303)
            if errors and not override:
                flash(
                    request,
                    "bad",
                    "There are open problems. Fix them, or tick “Approve anyway” and say why.",
                )
                return RedirectResponse(f"/documents/{doc_id}", status_code=303)
            if errors and not note.strip():
                flash(request, "bad", "Say why you approve despite the problems.")
                return RedirectResponse(f"/documents/{doc_id}", status_code=303)
        overridden = sorted({i["code"] for i in errors}) if action == "approve" else []
        if not st.decide(doc_id, action == "approve", who, doc.get("data"), note, overridden):
            flash(request, "bad", "This document was already decided.")
            return RedirectResponse(f"/documents/{doc_id}", status_code=303)
        verb = "Approved; export queued." if action == "approve" else "Rejected."
        flash(request, "ok", f"{doc['filename']}: {verb}")
        nxt = next((r for r in st.recent("review") if r["id"] != doc_id), None)
        return RedirectResponse(f"/documents/{nxt['id']}" if nxt else "/", status_code=303)

    @app.post("/documents/{doc_id}/retry")
    def retry(
        request: Request, who: User, doc_id: str, csrf: Annotated[str, Form()]
    ) -> RedirectResponse:
        """Read a failed document again."""
        check_csrf(request, csrf)
        if st.retry(doc_id, who):
            flash(request, "ok", "Queued again.")
        else:
            flash(request, "bad", "Only failed documents can be retried.")
        return RedirectResponse("/?tab=failed", status_code=303)

    # ------------------------------------------------------------------ exports
    @app.get("/exports", response_class=HTMLResponse)
    def exports_page(request: Request, who: User) -> HTMLResponse:
        """Show exports that gave up after their retries."""
        return render(request, "exports.html", dead=st.dead_exports(), sheet=s.sheet_backend)

    @app.post("/exports/{export_id}/retry")
    def retry_export(
        request: Request, who: User, export_id: int, csrf: Annotated[str, Form()]
    ) -> RedirectResponse:
        """Try a dead export again."""
        check_csrf(request, csrf)
        if st.retry_export(export_id, who):
            flash(request, "ok", "Export queued again.")
        else:
            flash(request, "bad", "That export is not waiting for a retry.")
        return RedirectResponse("/exports", status_code=303)

    # ------------------------------------------------------------------ API
    def bearer(authorization: Annotated[str, Header()] = "") -> None:
        token = s.api_token.get_secret_value()
        if not token or not hmac.compare_digest(authorization.encode(), f"Bearer {token}".encode()):
            raise HTTPException(
                status_code=401, detail="invalid token", headers={"WWW-Authenticate": "Bearer"}
            )

    @app.post("/api/v1/documents", status_code=202, dependencies=[Depends(bearer)])
    async def api_upload(file: Annotated[UploadFile, File()]) -> JSONResponse:
        """Submit one file; an identical file returns the existing document (idempotent)."""
        data = await file.read(MAX_BYTES + 1)
        try:
            up = check(data)
        except RejectedError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        doc_id, new = st.add(up, (file.filename or "upload").rsplit("/", 1)[-1][:120], "api")
        doc = st.get(doc_id) or {}
        return JSONResponse(
            {"id": doc_id, "status": doc.get("status"), "created": new},
            status_code=202 if new else 200,
        )

    @app.get("/api/v1/documents/{doc_id}", dependencies=[Depends(bearer)])
    def api_get(doc_id: str) -> dict[str, Any]:
        """Status, decision reasons and (once approved) the validated data."""
        doc = _doc(doc_id)
        approved = doc["status"] in ("auto_approved", "approved", "exported")
        return {
            "id": doc_id,
            "status": doc["status"],
            "doc_type": doc["doc_type"],
            "reasons": doc["reasons"] or [],
            "data": doc["data"] if approved else None,
            "exports": [
                {"target": e["target"], "status": e["status"], "external_id": e["external_id"]}
                for e in st.exports_of(doc_id)
            ],
        }

    return app
