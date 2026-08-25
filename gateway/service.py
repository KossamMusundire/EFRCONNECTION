"""One in-flight PURCHASE per terminal to prevent duplicate charges."""

from __future__ import annotations

import logging
import threading
from decimal import Decimal, ROUND_HALF_UP

from config import Settings
from esocket_client import ESocketClient, MockESocketClient, PurchaseResult
from status import APPROVED, CREATED, PROCESSING
from store import PaymentStore, public_view

log = logging.getLogger(__name__)


class PaymentService:
    def __init__(self, settings: Settings, store: PaymentStore):
        self.settings = settings
        self.store = store
        self._terminal_locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()
        self._client = (
            MockESocketClient(settings) if settings.mock else ESocketClient(settings)
        )

    def _lock_for(self, terminal_id: str) -> threading.Lock:
        with self._locks_guard:
            return self._terminal_locks.setdefault(terminal_id, threading.Lock())

    def to_minor(self, amount: float) -> int:
        quant = Decimal(self.settings.amount_minor_units)
        major = Decimal(str(amount))
        return int((major * quant).quantize(Decimal("1"), rounding=ROUND_HALF_UP))

    def start_payment(
        self,
        *,
        pos_invoice: str,
        amount: float,
        terminal_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict:
        terminal = terminal_id or self.settings.terminal_id
        amount_minor = self.to_minor(amount)
        row = self.store.create(
            pos_invoice=pos_invoice.strip(),
            terminal_id=terminal,
            amount_major=float(amount),
            amount_minor=amount_minor,
            currency_code=self.settings.currency_code,
            idempotency_key=idempotency_key,
        )
        if row["status"] == CREATED:
            self.store.update(row["payment_id"], status=PROCESSING)
            row = self.store.get(row["payment_id"])
            thread = threading.Thread(
                target=self._run,
                args=(row["payment_id"],),
                daemon=True,
                name=f"verifone-{row['transaction_id']}",
            )
            thread.start()
        return public_view(self.store.get(row["payment_id"]))

    def get_payment(self, payment_id: str) -> dict | None:
        row = self.store.get(payment_id)
        return public_view(row) if row else None

    def get_by_invoice(self, pos_invoice: str) -> dict | None:
        row = self.store.get_by_invoice(pos_invoice)
        return public_view(row) if row else None

    def _run(self, payment_id: str) -> None:
        row = self.store.get(payment_id)
        if not row:
            return
        lock = self._lock_for(row["terminal_id"])

        def on_progress(event_id: str, _attrs: dict) -> None:
            self.store.update(payment_id, last_event=event_id, status=PROCESSING)

        with lock:
            result: PurchaseResult = self._client.purchase(
                terminal_id=row["terminal_id"],
                transaction_id=row["transaction_id"],
                amount_minor=row["amount_minor"],
                on_progress=on_progress,
            )
        fields = {
            "status": result.outcome,
            "last_event": result.last_event,
            "error_detail": result.error_detail,
        }
        attrs = result.attributes or {}
        for key in (
            "response_code",
            "action_code",
            "authorization_number",
            "retrieval_ref_nr",
            "merchant_id",
            "card_product_name",
            "pan_entry_mode",
        ):
            if attrs.get(key) is not None:
                fields[key] = attrs[key]
        self.store.update(payment_id, **fields)
        log.info(
            "payment %s invoice %s txn %s -> %s",
            payment_id,
            row["pos_invoice"],
            row["transaction_id"],
            result.outcome,
        )
        if result.outcome == APPROVED:
            log.info(
                "audit invoice=%s txn=%s auth=%s rrn=%s",
                row["pos_invoice"],
                row["transaction_id"],
                attrs.get("authorization_number"),
                attrs.get("retrieval_ref_nr"),
            )
