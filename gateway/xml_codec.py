"""Build and parse Postilion eSocket.POS XML without storing PAN data."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Iterator

from status import outcome_from_esocket

PAN_ATTRS = {
    "pan",
    "cardnumber",
    "card_number",
    "primaryaccountnumber",
    "track1",
    "track2",
    "track2equivalent",
    "emvdata",
    "iccdata",
}


def _local(tag: str) -> str:
    return tag.split("}", 1)[-1]


def _attrs(elem: ET.Element) -> dict[str, str]:
    return {_local(k): v for k, v in elem.attrib.items()}


def wrap_interface(inner: str, version: str, namespace: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<Esp:Interface Version="{version}" xmlns:Esp="{namespace}">'
        f"{inner}"
        "</Esp:Interface>"
    )


def build_init(terminal_id: str, version: str, namespace: str) -> str:
    inner = f'<Esp:Admin Action="INIT" TerminalId="{terminal_id}"/>'
    return wrap_interface(inner, version, namespace)


def build_purchase(
    *,
    terminal_id: str,
    transaction_id: str,
    amount_minor: int,
    currency_code: str,
    version: str,
    namespace: str,
) -> str:
    inner = (
        "<Esp:Transaction"
        f' CurrencyCode="{currency_code}"'
        f' TerminalId="{terminal_id}"'
        f' TransactionAmount="{amount_minor}"'
        f' TransactionId="{transaction_id}"'
        ' Type="PURCHASE"/>'
    )
    return wrap_interface(inner, version, namespace)


@dataclass
class ParsedMessage:
    kind: str  # event | transaction | admin | other
    attributes: dict[str, str] = field(default_factory=dict)
    event_id: str | None = None
    is_final: bool = False
    outcome: str | None = None


SENSITIVE_RE = re.compile(
    r'(?i)\b(pan|cardnumber|track[12]|emvdata|iccdata)\s*=\s*"[^"]*"'
)


def sanitize_xml(raw: str) -> str:
    return SENSITIVE_RE.sub(lambda m: m.group(0).split("=")[0] + '="REDACTED"', raw)


def split_interfaces(buffer: str) -> tuple[list[str], str]:
    """Split concatenated <Esp:Interface> documents. Return (complete, remainder)."""
    complete: list[str] = []
    remaining = buffer
    close = "</Esp:Interface>"
    while close in remaining:
        idx = remaining.index(close) + len(close)
        complete.append(remaining[:idx].strip())
        remaining = remaining[idx:]
    return complete, remaining


def parse_interface(xml_text: str) -> ParsedMessage:
    root = ET.fromstring(xml_text)
    for child in list(root) or [root]:
        name = _local(child.tag).lower()
        attrs = _attrs(child)
        if name == "event":
            return ParsedMessage(
                kind="event",
                attributes=attrs,
                event_id=attrs.get("EventId") or attrs.get("eventId"),
            )
        if name == "transaction":
            action = attrs.get("ActionCode")
            response = attrs.get("ResponseCode")
            outcome = outcome_from_esocket(action, response)
            return ParsedMessage(
                kind="transaction",
                attributes=attrs,
                is_final=outcome is not None,
                outcome=outcome,
            )
        if name == "admin":
            return ParsedMessage(kind="admin", attributes=attrs)
    return ParsedMessage(kind="other", attributes=_attrs(root))


def audit_fields(attrs: dict[str, str]) -> dict[str, str | None]:
    def get(*names: str) -> str | None:
        for name in names:
            if name in attrs:
                return attrs[name]
            for key, value in attrs.items():
                if key.lower() == name.lower():
                    return value
        return None

    product = get("CardProductName")
    pan_mode = get("PanEntryMode")
    return {
        "transaction_id": get("TransactionId"),
        "terminal_id": get("TerminalId"),
        "transaction_amount": get("TransactionAmount"),
        "response_code": get("ResponseCode"),
        "action_code": get("ActionCode"),
        "authorization_number": get("AuthorizationNumber"),
        "retrieval_ref_nr": get("RetrievalRefNr"),
        "merchant_id": get("MerchantId"),
        "card_product_name": product,
        "pan_entry_mode": pan_mode,
    }


def iter_sensitive_keys(attrs: dict[str, str]) -> Iterator[str]:
    for key in attrs:
        if key.lower() in PAN_ATTRS:
            yield key
