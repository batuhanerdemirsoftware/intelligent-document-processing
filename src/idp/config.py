"""Settings for each service, read from environment variables (see .env.example)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class _Base(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore")

    log_level: str = "INFO"
    log_format: Literal["json", "console"] = "json"


class AppSettings(_Base):
    """The review app and the worker (they share the database and the pipeline settings)."""

    database_url: str = "postgresql+psycopg://idp_app@localhost:5432/idp"
    buyer_name: str = "Alder & Finch Studio GmbH"
    supplier_master_csv: Path = ROOT / "data" / "suppliers.csv"
    auto_approve_threshold: float = Field(default=0.9, ge=0.5, le=1.0)
    # Review UI login: one shared reviewer account (see SECURITY.md).
    reviewer_username: str = "reviewer"
    reviewer_password: SecretStr = SecretStr("")
    session_secret: SecretStr = SecretStr("")
    secure_cookie: bool = False
    # API token for machine uploads (POST /api/v1/documents).
    api_token: SecretStr = SecretStr("")
    # LLM: offline mock by default; Gemini only for synthetic or consented data.
    llm_provider: Literal["mock", "gemini", "none"] = "mock"
    gemini_api_key: SecretStr = SecretStr("")
    gemini_model: str = "gemini-2.5-flash"
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    llm_timeout_seconds: float = 30.0
    llm_daily_token_budget: int = Field(default=200_000, ge=0)  # 0 = no cap
    # Exports: the accounting system (mock by default) and a spreadsheet.
    accounting_base_url: str = "http://accounting-mock:8000"
    accounting_api_token: SecretStr = SecretStr("")
    sheet_backend: Literal["file", "google"] = "file"
    export_dir: Path = Path("/exports")
    google_sheet_id: str = ""
    google_service_account_file: Path | None = None
    # Worker
    worker_poll_seconds: float = 2.0
    max_attempts: int = Field(default=5, ge=1, le=20)
    retry_base_seconds: int = Field(default=30, ge=1)


class AccountingSettings(_Base):
    """The mock accounting system."""

    database_url: str = "postgresql+psycopg://acct_mock@localhost:5432/mocks"
    api_token: SecretStr = SecretStr("")
    fault_injection: bool = False  # allows /__admin/faults (tests and demos only)
