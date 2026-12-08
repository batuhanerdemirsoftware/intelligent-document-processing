"""Integration fixtures: a real PostgreSQL with the same roles as production.

The compose `tests` service and CI set TEST_DATABASE_URL (role idp_app), TEST_OWNER_DATABASE_URL
(role idp_owner) and TEST_MOCKS_DATABASE_URL (role acct_mock), all on *_test databases.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, create_engine, text

from idp.accounting_mock.app import create_app as create_accounting
from idp.accounting_mock.store import AccountingStore
from idp.config import AccountingSettings, AppSettings
from idp.db.store import Store
from idp.web import app as web

ROOT = Path(__file__).resolve().parents[2]
APP_URL = os.environ.get("TEST_DATABASE_URL", "")
OWNER_URL = os.environ.get("TEST_OWNER_DATABASE_URL", "")
MOCKS_URL = os.environ.get("TEST_MOCKS_DATABASE_URL", "")
PASSWORD = "test-reviewer-pw"
API_TOKEN = "test-api-token"
ACCT_TOKEN = "test-acct-token"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    if APP_URL and OWNER_URL and MOCKS_URL:
        return
    skip = pytest.mark.skip(reason="TEST_*DATABASE_URL not set (run `make test`)")
    for item in items:
        if "integration" in str(item.path):
            item.add_marker(skip)


@pytest.fixture(scope="session")
def owner_engine() -> Engine:
    os.environ["MIGRATIONS_DATABASE_URL"] = OWNER_URL
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    return create_engine(OWNER_URL)


@pytest.fixture(scope="session")
def app_engine(owner_engine: Engine) -> Engine:
    return create_engine(APP_URL)


@pytest.fixture
def store(owner_engine: Engine, app_engine: Engine) -> Store:
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE idp.documents, idp.files, idp.exports, idp.field_edits, "
                "idp.llm_calls, idp.audit_log RESTART IDENTITY CASCADE"
            )
        )
    return Store(app_engine)


def settings(**overrides: object) -> AppSettings:
    base: dict[str, object] = {
        "database_url": APP_URL,
        "reviewer_password": SecretStr(PASSWORD),
        "session_secret": SecretStr("test-session-secret-0123456789abcdef"),
        "api_token": SecretStr(API_TOKEN),
        "accounting_api_token": SecretStr(ACCT_TOKEN),
        "log_format": "console",
    }
    return AppSettings(**(base | overrides))  # type: ignore[arg-type]


@pytest.fixture
def client(store: Store) -> Iterator[TestClient]:
    app = web.create_app(settings(), store)
    with TestClient(app, base_url="http://testserver") as c:
        yield c


def csrf_of(html: str) -> str:
    """The CSRF token embedded in a page."""
    return html.split('name="csrf" value="')[1].split('"')[0]


def login(c: TestClient, password: str = PASSWORD) -> str:
    """Log in and return the CSRF token of the new session (login starts a fresh session)."""
    r = c.post(
        "/login",
        data={"username": "reviewer", "password": password, "csrf": csrf_of(c.get("/login").text)},
    )
    return csrf_of(r.text)


@pytest.fixture
def reviewer(client: TestClient) -> tuple[TestClient, str]:
    return client, login(client)


@pytest.fixture
def accounting() -> Iterator[TestClient]:
    engine = create_engine(MOCKS_URL)
    st = AccountingStore(engine)
    st.init()
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE acct.bills, acct.idempotency_keys RESTART IDENTITY"))
    app = create_accounting(
        AccountingSettings(
            database_url=MOCKS_URL,
            api_token=SecretStr(ACCT_TOKEN),
            fault_injection=True,
            log_format="console",
        ),
        st,
    )
    with TestClient(app) as c:
        yield c
