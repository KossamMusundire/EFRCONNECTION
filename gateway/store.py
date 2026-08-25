"""SQLite persistence for invoice ↔ eSocket transaction matching."""

from __future__ import annotations

import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from status import CREATED, PROCESSING, cashier_message

_CREATE = """
CREATE TABLE IF NOT EXISTS payments (
    payment_id TEXT PRIMARY KEY,
    pos_invoice TEXT NOT NULL,
    transaction_id TEXT NOT NULL UNIQUE,
    terminal_id TEXT NOT NULL,
    amount_major REAL NOT NULL,
    amount_minor INTEGER NOT NULL,
    currency_code TEXT NOT NULL,
    idempotency_key TEXT,
    status TEXT NOT NULL,
    response_code TEXT,
    action_code TEXT,
    authorization_number TEXT,
    retrieval_ref_nr TEXT,
    merchant_id TEXT,
    card_product_name TEXT,
    pan_entry_mode TEXT,
    last_event TEXT,
    error_detail TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_payments_idempotency
    ON payments(idempotency_key);
CREATE INDEX IF NOT EXISTS idx_payments_invoice ON payments(pos_invoice);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def generate_transaction_id(conn: sqlite3.Connection) -> str:
    """Numeric id of the form YYYYMMDD + 4-digit sequence, e.g. 202608250001."""
    day = datetime.now().strftime("%Y%m%d")
    row = conn.execute(
        "SELECT transaction_id FROM payments WHERE transaction_id LIKE ? "
        "ORDER BY transaction_id DESC LIMIT 1",
        (f"{day}%",),
    ).fetchone()
    seq = 1
    if row:
        try:
            seq = int(row["transaction_id"][8:]) + 1
        except (TypeError, ValueError):
            seq = 1
    return f"{day}{seq:04d}"


class PaymentStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._lock = threading.Lock()
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(_CREATE)
                conn.commit()
            finally:
                conn.close()

    def create(
        self,
        *,
        pos_invoice: str,
        terminal_id: str,
        amount_major: float,
        amount_minor: int,
        currency_code: str,
        idempotency_key: str | None,
    ) -> dict[str, Any]:
        with self._lock:
            conn = self._connect()
            try:
                if idempotency_key:
                    existing = conn.execute(
                        "SELECT * FROM payments WHERE idempotency_key = ? "
                        "AND status IN ('CREATED', 'PROCESSING', 'APPROVED', 'UNKNOWN') "
                        "ORDER BY created_at DESC LIMIT 1",
                        (idempotency_key,),
                    ).fetchone()
                    if existing:
                        return dict(existing)

                inflight = conn.execute(
                    "SELECT * FROM payments WHERE pos_invoice = ? AND status IN (?, ?)",
                    (pos_invoice, CREATED, PROCESSING),
                ).fetchone()
                if inflight:
                    return dict(inflight)

                unknown = conn.execute(
                    "SELECT * FROM payments WHERE pos_invoice = ? AND status = 'UNKNOWN' "
                    "ORDER BY created_at DESC LIMIT 1",
                    (pos_invoice,),
                ).fetchone()
                if unknown:
                    return dict(unknown)

                approved = conn.execute(
                    "SELECT * FROM payments WHERE pos_invoice = ? AND status = 'APPROVED'",
                    (pos_invoice,),
                ).fetchone()
                if approved:
                    return dict(approved)

                payment_id = str(uuid.uuid4())
                txn_id = generate_transaction_id(conn)
                now = _now()
                conn.execute(
                    """
                    INSERT INTO payments (
                        payment_id, pos_invoice, transaction_id, terminal_id,
                        amount_major, amount_minor, currency_code, idempotency_key,
                        status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        payment_id,
                        pos_invoice,
                        txn_id,
                        terminal_id,
                        amount_major,
                        amount_minor,
                        currency_code,
                        idempotency_key,
                        CREATED,
                        now,
                        now,
                    ),
                )
                conn.commit()
                return dict(conn.execute(
                    "SELECT * FROM payments WHERE payment_id = ?",
                    (payment_id,),
                ).fetchone())
            finally:
                conn.close()

    def get(self, payment_id: str) -> dict[str, Any] | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM payments WHERE payment_id = ?",
                (payment_id,),
            ).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def get_by_invoice(self, pos_invoice: str) -> dict[str, Any] | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM payments WHERE pos_invoice = ? "
                "ORDER BY created_at DESC LIMIT 1",
                (pos_invoice,),
            ).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def update(self, payment_id: str, **fields: Any) -> dict[str, Any] | None:
        if not fields:
            return self.get(payment_id)
        fields["updated_at"] = _now()
        assignments = ", ".join(f"{k} = ?" for k in fields)
        values = list(fields.values()) + [payment_id]
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    f"UPDATE payments SET {assignments} WHERE payment_id = ?",
                    values,
                )
                conn.commit()
                row = conn.execute(
                    "SELECT * FROM payments WHERE payment_id = ?",
                    (payment_id,),
                ).fetchone()
                return dict(row) if row else None
            finally:
                conn.close()


def public_view(row: dict[str, Any]) -> dict[str, Any]:
    status = row["status"]
    return {
        "payment_id": row["payment_id"],
        "pos_invoice": row["pos_invoice"],
        "transaction_id": row["transaction_id"],
        "terminal_id": row["terminal_id"],
        "amount": row["amount_major"],
        "currency_code": row["currency_code"],
        "status": status,
        "cashier_message": cashier_message(status),
        "response_code": row.get("response_code"),
        "action_code": row.get("action_code"),
        "authorization_number": row.get("authorization_number"),
        "retrieval_ref_nr": row.get("retrieval_ref_nr"),
        "merchant_id": row.get("merchant_id"),
        "card_product_name": row.get("card_product_name"),
        "pan_entry_mode": row.get("pan_entry_mode"),
        "last_event": row.get("last_event"),
        "error_detail": row.get("error_detail"),
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
    }
