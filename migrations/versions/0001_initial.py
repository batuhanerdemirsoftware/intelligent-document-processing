"""idp schema: documents, files, export outbox, field edits, LLM calls, audit log.

Revision ID: 0001
Revises:
Create Date: 2026-12-08
"""

from __future__ import annotations

from alembic import op

from idp.db.tables import SCHEMA, metadata

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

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


def upgrade() -> None:
    bind = op.get_bind()
    metadata.create_all(bind)
    for table, privileges in GRANTS.items():
        op.execute(f"GRANT {privileges} ON {SCHEMA}.{table} TO {APP_ROLE}")
    op.execute(f"GRANT USAGE ON ALL SEQUENCES IN SCHEMA {SCHEMA} TO {APP_ROLE}")


def downgrade() -> None:
    metadata.drop_all(op.get_bind())
