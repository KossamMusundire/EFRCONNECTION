"""TCP session with Postilion eSocket.POS.

Keeps the socket open through terminal events until a final Transaction
result arrives. A dropped connection after PURCHASE is sent is UNKNOWN,
never an automatic decline.
"""

from __future__ import annotations

import logging
import socket
from dataclasses import dataclass
from typing import Callable

from config import Settings
from status import APPROVED, DECLINED, FAILED, UNKNOWN
from xml_codec import (
    ParsedMessage,
    audit_fields,
    build_init,
    build_purchase,
    parse_interface,
    sanitize_xml,
    split_interfaces,
)

log = logging.getLogger(__name__)

ProgressCallback = Callable[[str, dict], None]


@dataclass
class PurchaseResult:
    outcome: str
    attributes: dict
    last_event: str | None = None
    error_detail: str | None = None


class ESocketError(Exception):
    pass


class ESocketClient:
    def __init__(self, settings: Settings):
        self.settings = settings

    def purchase(
        self,
        *,
        terminal_id: str,
        transaction_id: str,
        amount_minor: int,
        on_progress: ProgressCallback | None = None,
    ) -> PurchaseResult:
        xml = build_purchase(
            terminal_id=terminal_id,
            transaction_id=transaction_id,
            amount_minor=amount_minor,
            currency_code=self.settings.currency_code,
            version=self.settings.interface_version,
            namespace=self.settings.namespace,
        )
        sock: socket.socket | None = None
        sent = False
        last_event: dict[str, str | None] = {"id": None}

        def remember(msg: ParsedMessage, cb: ProgressCallback | None) -> None:
            if msg.kind == "event":
                last_event["id"] = msg.event_id
            self._progress(msg, cb)

        try:
            sock = self._connect()
            self._send(sock, build_init(
                terminal_id,
                self.settings.interface_version,
                self.settings.namespace,
            ))
            try:
                self._read_until(
                    sock,
                    timeout=self.settings.connect_timeout_seconds,
                    stop=lambda msg: msg.kind in {"admin", "event", "transaction"},
                )
            except (TimeoutError, socket.timeout):
                log.info("No INIT acknowledgement; sending PURCHASE anyway")
            self._send(sock, xml)
            sent = True
            final = self._read_until(
                sock,
                timeout=self.settings.purchase_timeout_seconds,
                stop=lambda msg: bool(msg.is_final),
                on_message=lambda msg: remember(msg, on_progress),
            )
            if final is None or not final.is_final:
                return PurchaseResult(
                    outcome=UNKNOWN,
                    attributes={},
                    last_event=last_event["id"],
                    error_detail="Connection closed before a final eSocket result",
                )
            return PurchaseResult(
                outcome=final.outcome or UNKNOWN,
                attributes=audit_fields(final.attributes),
                last_event=last_event["id"] or final.event_id,
            )
        except (TimeoutError, socket.timeout) as exc:
            detail = (
                f"timeout after PURCHASE sent: {exc}"
                if sent
                else f"connect/init timeout: {exc}"
            )
            log.warning("eSocket timeout: %s", detail)
            return PurchaseResult(
                outcome=UNKNOWN if sent else FAILED,
                attributes={},
                last_event=last_event["id"],
                error_detail=detail,
            )
        except OSError as exc:
            log.warning("eSocket transport error: %s", exc)
            return PurchaseResult(
                outcome=UNKNOWN if sent else FAILED,
                attributes={},
                last_event=last_event["id"],
                error_detail=str(exc),
            )
        finally:
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass

    def _progress(self, msg: ParsedMessage, on_progress: ProgressCallback | None) -> None:
        if on_progress and msg.kind == "event":
            on_progress(msg.event_id or "EVENT", msg.attributes)

    def _connect(self) -> socket.socket:
        sock = socket.create_connection(
            (self.settings.esocket_host, self.settings.esocket_port),
            timeout=self.settings.connect_timeout_seconds,
        )
        sock.settimeout(self.settings.purchase_timeout_seconds)
        return sock

    def _send(self, sock: socket.socket, xml: str) -> None:
        log.info("eSocket send: %s", sanitize_xml(xml)[:500])
        sock.sendall(xml.encode("utf-8"))

    def _read_until(
        self,
        sock: socket.socket,
        *,
        timeout: float,
        stop: Callable[[ParsedMessage], bool],
        on_message: Callable[[ParsedMessage], None] | None = None,
    ) -> ParsedMessage | None:
        sock.settimeout(timeout)
        buffer = ""
        while True:
            chunk = sock.recv(8192)
            if not chunk:
                return None
            buffer += chunk.decode("utf-8", errors="replace")
            documents, buffer = split_interfaces(buffer)
            for doc in documents:
                log.info("eSocket recv: %s", sanitize_xml(doc)[:800])
                msg = parse_interface(doc)
                if on_message:
                    on_message(msg)
                if stop(msg):
                    return msg


class MockESocketClient:
    """Deterministic stand-in for tests and dry runs. Amount 13.13 forces decline."""

    def __init__(self, settings: Settings):
        self.settings = settings

    def purchase(
        self,
        *,
        terminal_id: str,
        transaction_id: str,
        amount_minor: int,
        on_progress: ProgressCallback | None = None,
    ) -> PurchaseResult:
        if on_progress:
            on_progress("PROMPT_TRANSACTION_PROCESSING", {"TerminalId": terminal_id})
        if amount_minor == 1313:
            return PurchaseResult(
                outcome=DECLINED,
                attributes={
                    "transaction_id": transaction_id,
                    "terminal_id": terminal_id,
                    "transaction_amount": str(amount_minor),
                    "response_code": "05",
                    "action_code": "DECLINE",
                    "authorization_number": None,
                    "retrieval_ref_nr": None,
                    "merchant_id": "MOCK",
                    "card_product_name": "VISA",
                    "pan_entry_mode": "CHIP",
                },
                last_event="PROMPT_TRANSACTION_PROCESSING",
            )
        if amount_minor == 9999:
            return PurchaseResult(
                outcome=UNKNOWN,
                attributes={},
                last_event="PROMPT_TRANSACTION_PROCESSING",
                error_detail="simulated disconnect after PURCHASE",
            )
        return PurchaseResult(
            outcome=APPROVED,
            attributes={
                "transaction_id": transaction_id,
                "terminal_id": terminal_id,
                "transaction_amount": str(amount_minor),
                "response_code": "00",
                "action_code": "APPROVE",
                "authorization_number": "114600",
                "retrieval_ref_nr": "000000059783",
                "merchant_id": "MOCKMERCHANT",
                "card_product_name": "VISA",
                "pan_entry_mode": "CHIP",
            },
            last_event="PROMPT_TRANSACTION_PROCESSING",
        )
