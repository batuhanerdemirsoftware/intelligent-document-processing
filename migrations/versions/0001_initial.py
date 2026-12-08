"""idp schema: documents, files, export outbox, field edits, LLM calls, audit log.

Revision ID: 0001
Revises:
Create Date: 2026-12-08
"""

from __future__ import annotations

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "idp"
APP_ROLE = "idp_app"
# Least privilege for the running app and worker: no DDL, no DELETE; edits, LLM calls and the
# audit log are append-only.
GRANTS = {
    "documents": "SELECT, INSERT, UPDATE",
    "files": "SELECT, INSERT",
    "exports": "SELECT, INSERT, UPDATE",
    "field_edits": "SELECT, INSERT",
    "llm_calls": "SELECT, INSERT",
    "audit_log": "SELECT, INSERT",
}


# Frozen DDL (compiled once from idp/db/tables.py): later changes to tables.py need a new
# revision and never alter this one. tests/integration checks the two still agree.
DDL = [
    """
CREATE TABLE idp.audit_log (
    id BIGSERIAL NOT NULL,
    action TEXT NOT NULL,
    actor TEXT NOT NULL,
    document_id TEXT,
    detail JSONB DEFAULT '{}' NOT NULL,
    at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id)
)
""",
    """
CREATE TABLE idp.documents (
    id TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    filename TEXT NOT NULL,
    media_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    pages INTEGER,
    ocr TEXT,
    status TEXT DEFAULT 'queued' NOT NULL,
    doc_type TEXT,
    language TEXT,
    extraction JSONB,
    data JSONB,
    reasons JSONB,
    supplier_id TEXT,
    supplier_name TEXT,
    invoice_number TEXT,
    total NUMERIC(14, 2),
    issue_date DATE,
    duplicate_of TEXT,
    attempts INTEGER DEFAULT '0' NOT NULL,
    next_attempt_at TIMESTAMP WITH TIME ZONE DEFAULT now(),
    last_error TEXT,
    reviewed_by TEXT,
    reviewed_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (sha256)
)
""",
    """
CREATE INDEX documents_invoice_key ON idp.documents (supplier_id, invoice_number)
""",
    """
CREATE INDEX documents_queue ON idp.documents (status, next_attempt_at)
""",
    """
CREATE TABLE idp.llm_calls (
    id BIGSERIAL NOT NULL,
    document_id TEXT,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    fields JSONB NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    ok TEXT NOT NULL,
    error TEXT,
    at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id)
)
""",
    """
CREATE TABLE idp.exports (
    id BIGSERIAL NOT NULL,
    document_id TEXT NOT NULL,
    target TEXT NOT NULL,
    status TEXT DEFAULT 'pending' NOT NULL,
    attempts INTEGER DEFAULT '0' NOT NULL,
    next_attempt_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    last_error TEXT,
    external_id TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(document_id) REFERENCES idp.documents (id)
)
""",
    """
CREATE UNIQUE INDEX exports_once ON idp.exports (document_id, target)
""",
    """
CREATE INDEX exports_queue ON idp.exports (status, next_attempt_at)
""",
    """
CREATE TABLE idp.field_edits (
    id BIGSERIAL NOT NULL,
    document_id TEXT NOT NULL,
    field TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT,
    old_confidence NUMERIC(4, 3),
    actor TEXT NOT NULL,
    at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(document_id) REFERENCES idp.documents (id)
)
""",
    """
CREATE TABLE idp.files (
    document_id TEXT NOT NULL,
    data BYTEA NOT NULL,
    PRIMARY KEY (document_id),
    FOREIGN KEY(document_id) REFERENCES idp.documents (id) ON DELETE CASCADE
)
""",
]


def upgrade() -> None:
    for statement in DDL:
        op.execute(statement)
    for table, privileges in GRANTS.items():
        op.execute(f"GRANT {privileges} ON {SCHEMA}.{table} TO {APP_ROLE}")
    op.execute(f"GRANT USAGE ON ALL SEQUENCES IN SCHEMA {SCHEMA} TO {APP_ROLE}")


def downgrade() -> None:
    for table in ("audit_log", "llm_calls", "field_edits", "exports", "files", "documents"):
        op.execute(f"DROP TABLE IF EXISTS {SCHEMA}.{table}")
