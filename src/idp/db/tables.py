"""The idp schema: documents and their files, the export outbox, edits, LLM calls, audit."""

from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    Numeric,
    Table,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB

SCHEMA = "idp"
metadata = MetaData(schema=SCHEMA)


documents = Table(
    "documents",
    metadata,
    Column("id", Text, primary_key=True),
    Column("sha256", Text, nullable=False, unique=True),  # the same file is stored once
    Column("filename", Text, nullable=False),
    Column("media_type", Text, nullable=False),
    Column("size_bytes", Integer, nullable=False),
    Column("pages", Integer),
    Column("ocr", Text),  # "yes" / "no" once read
    # queued -> processing -> auto_approved | needs_review -> approved | rejected; failed
    Column("status", Text, nullable=False, server_default="queued"),
    Column("doc_type", Text),
    Column("language", Text),
    Column("extraction", JSONB),
    Column("data", JSONB),
    Column("reasons", JSONB),
    Column("supplier_id", Text),
    Column("supplier_name", Text),
    Column("invoice_number", Text),
    Column("total", Numeric(14, 2)),
    Column("issue_date", Date),
    Column("duplicate_of", Text),
    Column("attempts", Integer, nullable=False, server_default="0"),
    Column("next_attempt_at", DateTime(timezone=True), server_default=func.now()),
    Column("last_error", Text),
    Column("reviewed_by", Text),
    Column("reviewed_at", DateTime(timezone=True)),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)
Index("documents_queue", documents.c.status, documents.c.next_attempt_at)
Index("documents_invoice_key", documents.c.supplier_id, documents.c.invoice_number)

files = Table(
    "files",
    metadata,
    Column(
        "document_id",
        Text,
        ForeignKey(f"{SCHEMA}.documents.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("data", LargeBinary, nullable=False),
)

# Outbox: one row per (document, target); the worker delivers with retries and backoff.
exports = Table(
    "exports",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("document_id", Text, ForeignKey(f"{SCHEMA}.documents.id"), nullable=False),
    Column("target", Text, nullable=False),  # accounting | sheet
    Column("status", Text, nullable=False, server_default="pending"),  # pending|done|dead
    Column("attempts", Integer, nullable=False, server_default="0"),
    Column("next_attempt_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("last_error", Text),
    Column("external_id", Text),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)
Index("exports_once", exports.c.document_id, exports.c.target, unique=True)
Index("exports_queue", exports.c.status, exports.c.next_attempt_at)

field_edits = Table(
    "field_edits",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("document_id", Text, ForeignKey(f"{SCHEMA}.documents.id"), nullable=False),
    Column("field", Text, nullable=False),
    Column("old_value", Text),
    Column("new_value", Text),
    Column("old_confidence", Numeric(4, 3)),
    Column("actor", Text, nullable=False),
    Column("at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

llm_calls = Table(
    "llm_calls",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("document_id", Text),
    Column("provider", Text, nullable=False),
    Column("model", Text, nullable=False),
    Column("fields", JSONB, nullable=False),
    Column("input_tokens", Integer, nullable=False),
    Column("output_tokens", Integer, nullable=False),
    Column("ok", Text, nullable=False),
    Column("error", Text),
    Column("at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

audit_log = Table(
    "audit_log",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("action", Text, nullable=False),
    Column("actor", Text, nullable=False),
    Column("document_id", Text),
    Column("detail", JSONB, nullable=False, server_default="{}"),
    Column("at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)
