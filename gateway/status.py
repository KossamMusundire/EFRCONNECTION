"""Cashier-facing status mapping. Internal protocol details stay here."""

from __future__ import annotations

CREATED = "CREATED"
PROCESSING = "PROCESSING"
APPROVED = "APPROVED"
DECLINED = "DECLINED"
UNKNOWN = "UNKNOWN"
FAILED = "FAILED"

CASHIER_MESSAGES = {
    CREATED: "Please complete payment on terminal",
    PROCESSING: "Please complete payment on terminal",
    APPROVED: "Payment approved",
    DECLINED: "Card payment declined. Please try again or select another payment method.",
    FAILED: "Could not reach the card terminal. The card was not charged. Please try again.",
    UNKNOWN: (
        "Payment status could not be confirmed. "
        "Do not charge the card again until this payment is checked."
    ),
}


def cashier_message(status: str) -> str:
    return CASHIER_MESSAGES.get(status, CASHIER_MESSAGES[UNKNOWN])


def outcome_from_esocket(action_code: str | None, response_code: str | None) -> str | None:
    """Return a final status if this is a completed transaction, else None."""
    if action_code is None and response_code is None:
        return None
    code = (response_code or "").strip()
    action = (action_code or "").strip().upper()
    if code == "00" or action in {"APPROVE", "APPROVED"}:
        return APPROVED
    if action or code:
        return DECLINED
    return None
