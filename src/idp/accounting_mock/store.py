"""Bills and idempotency keys of the mock accounting system (schema `acct`)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    Engine,
    Integer,
    MetaData,
    Table,
    Text,
    func,
    insert,
    select,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert

metadata = MetaData(schema="acct")
bills = Table(
    "bills",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("number", Text, nullable=False, unique=True),
    Column("vendor_id", Text, nullable=False),
    Column("body", JSONB, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)
idempotency = Table(
    "idempotency_keys",
    metadata,
    Column("key", Text, primary_key=True),
    Column("request_sha256", Text, nullable=False),
    Column("status", Integer, nullable=False),
    Column("response", JSONB, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)


class DuplicateBillError(Exception):
    """Raised when the vendor's invoice number is already booked under another key."""


class KeyReusedError(Exception):
    """The Idempotency-Key was used before with a different request body."""


@dataclass
class Stored:
    """The response stored for a key (replayed on a retry)."""

    status: int
    body: dict[str, Any]
    replayed: bool


def fingerprint(payload: dict[str, Any]) -> str:
    """Stable hash of a request body."""
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


class AccountingStore:
    """Bills keyed by an Idempotency-Key (one bill per key, ever)."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def init(self) -> None:
        """Create the tables (the mock owns its schema)."""
        metadata.create_all(self.engine)

    def create_bill(self, key: str, vendor_id: str, payload: dict[str, Any]) -> Stored:
        """Book a bill once per key; a retry with the same key and body gets the same answer."""
        digest = fingerprint(payload)
        with self.engine.begin() as conn:
            # Serialise requests with the same key: the first one wins, the rest replay it.
            conn.execute(select(func.pg_advisory_xact_lock(func.hashtext(key))))
            # ... and requests for the same vendor invoice under different keys (duplicate check).
            invoice = f"{vendor_id}|{payload['invoice_number']}"
            conn.execute(select(func.pg_advisory_xact_lock(func.hashtext(invoice))))
            row = conn.execute(select(idempotency).where(idempotency.c.key == key)).first()
            if row is not None:
                if row.request_sha256 != digest:
                    raise KeyReusedError
                return Stored(row.status, dict(row.response), True)
            booked = conn.execute(
                select(bills.c.number).where(
                    bills.c.vendor_id == vendor_id,
                    bills.c.body["invoice_number"].astext == str(payload["invoice_number"]),
                )
            ).scalar()
            if booked is not None:
                raise DuplicateBillError(booked)
            bill_id = conn.execute(
                insert(bills)
                .values(
                    number="pending-" + digest[:16] + key[:40], vendor_id=vendor_id, body=payload
                )
                .returning(bills.c.id)
            ).scalar_one()
            number = f"BILL-{bill_id:05d}"
            conn.execute(bills.update().where(bills.c.id == bill_id).values(number=number))
            body = {
                "id": number,
                "status": "booked",
                "vendor_id": vendor_id,
                "gross_amount": payload["gross_amount"],
                "currency": payload["currency"],
            }
            conn.execute(
                pg_insert(idempotency).values(
                    key=key, request_sha256=digest, status=201, response=body
                )
            )
        return Stored(201, body, False)

    def recent(self, limit: int = 100) -> list[dict[str, Any]]:
        """Newest bills first."""
        with self.engine.connect() as conn:
            rows = conn.execute(select(bills).order_by(bills.c.id.desc()).limit(limit))
            return [dict(r._mapping) for r in rows]

    def count(self) -> int:
        """Return the number of bills."""
        with self.engine.connect() as conn:
            return int(conn.execute(select(func.count()).select_from(bills)).scalar_one())
