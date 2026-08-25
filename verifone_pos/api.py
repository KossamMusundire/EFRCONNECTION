"""ERPNext-facing API. Cashiers never see eSocket XML or TCP."""

from __future__ import annotations

import frappe
import requests
from frappe.utils.password import get_decrypted_password


def _settings():
    if not frappe.db.exists("DocType", "Verifone Settings"):
        frappe.throw("Verifone POS is not installed")
    doc = frappe.get_single("Verifone Settings")
    if not doc.gateway_url:
        frappe.throw("Set Gateway URL in Verifone Settings")
    return doc


def _api_key(settings) -> str:
    return get_decrypted_password(
        "Verifone Settings", "Verifone Settings", "api_key"
    ) or ""


def _gateway_request(method: str, path: str, payload=None):
    settings = _settings()
    url = settings.gateway_url.rstrip("/") + path
    headers = {
        "Authorization": f"Bearer {_api_key(settings)}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    try:
        response = requests.request(
            method,
            url,
            headers=headers,
            json=payload,
            timeout=30,
        )
    except requests.RequestException as exc:
        frappe.throw(
            "Could not reach the card payment gateway. "
            "Check that the on-site gateway is running and HTTPS is available."
        )
        raise exc
    if response.status_code == 401:
        frappe.throw("Card payment gateway rejected the API key")
    if response.status_code >= 400:
        try:
            detail = response.json().get("error") or response.text
        except Exception:
            detail = response.text
        frappe.throw(f"Card payment gateway error: {detail}")
    return response.json()


def _upsert_attempt(payload: dict) -> str:
    existing = frappe.db.get_value(
        "Verifone Payment Attempt",
        {"payment_id": payload["payment_id"]},
        "name",
    )
    values = {
        "pos_invoice": payload.get("pos_invoice"),
        "status": payload.get("status"),
        "payment_id": payload.get("payment_id"),
        "transaction_id": payload.get("transaction_id"),
        "terminal_id": payload.get("terminal_id"),
        "amount": payload.get("amount"),
        "response_code": payload.get("response_code"),
        "action_code": payload.get("action_code"),
        "authorization_number": payload.get("authorization_number"),
        "retrieval_ref_nr": payload.get("retrieval_ref_nr"),
        "merchant_id": payload.get("merchant_id"),
        "card_product_name": payload.get("card_product_name"),
        "pan_entry_mode": payload.get("pan_entry_mode"),
        "cashier_message": payload.get("cashier_message"),
        "error_detail": payload.get("error_detail"),
    }
    if existing:
        doc = frappe.get_doc("Verifone Payment Attempt", existing)
        doc.update(values)
        doc.save(ignore_permissions=True)
        return doc.name
    doc = frappe.get_doc({"doctype": "Verifone Payment Attempt", **values})
    doc.insert(ignore_permissions=True)
    return doc.name


def _apply_approved_to_invoice(pos_invoice: str, payload: dict) -> None:
    settings = _settings()
    invoice = frappe.get_doc("POS Invoice", pos_invoice)
    if invoice.docstatus == 1:
        return

    already = False
    for row in invoice.payments or []:
        if row.mode_of_payment == settings.mode_of_payment and abs(
            (row.amount or 0) - invoice.grand_total
        ) < 0.00001:
            already = True
            break
    if not already:
        invoice.append(
            "payments",
            {
                "mode_of_payment": settings.mode_of_payment,
                "amount": invoice.grand_total,
            },
        )

    invoice.paid_amount = invoice.grand_total
    invoice.base_paid_amount = invoice.grand_total
    invoice.change_amount = 0
    invoice.base_change_amount = 0
    remark = (
        f"Verifone txn {payload.get('transaction_id')} "
        f"auth {payload.get('authorization_number')} "
        f"RRN {payload.get('retrieval_ref_nr')}"
    )
    invoice.remarks = ((invoice.remarks or "") + "\n" + remark).strip()
    invoice.save(ignore_permissions=True)

    attempt_name = frappe.db.get_value(
        "Verifone Payment Attempt",
        {"payment_id": payload["payment_id"]},
        "name",
    )
    if attempt_name:
        frappe.db.set_value(
            "Verifone Payment Attempt",
            attempt_name,
            "completed_in_erpnext",
            1,
        )


@frappe.whitelist()
def start_card_payment(pos_invoice: str, amount=None):
    """Called when the cashier selects Card. Returns PROCESSING immediately."""
    invoice = frappe.get_doc("POS Invoice", pos_invoice)
    if invoice.docstatus == 1:
        frappe.throw("This invoice is already submitted")
    pay_amount = float(amount if amount is not None else invoice.grand_total)
    if abs(pay_amount - float(invoice.grand_total)) > 0.009:
        frappe.throw("Card amount must match the POS Invoice total")

    settings = _settings()
    payload = _gateway_request(
        "POST",
        "/v1/payments",
        {
            "pos_invoice": invoice.name,
            "amount": pay_amount,
            "terminal_id": settings.terminal_id or None,
            "idempotency_key": f"{invoice.name}:{pay_amount:.2f}",
        },
    )
    _upsert_attempt(payload)
    frappe.db.commit()
    return payload


@frappe.whitelist()
def poll_card_payment(payment_id: str, apply_on_approve: int = 1):
    """Poll gateway. Only APPROVED records the ERPNext payment."""
    payload = _gateway_request("GET", f"/v1/payments/{payment_id}")
    _upsert_attempt(payload)

    if payload.get("status") == "APPROVED" and int(apply_on_approve or 0):
        _apply_approved_to_invoice(payload["pos_invoice"], payload)
    elif payload.get("status") != "APPROVED":
        # Explicit: declined / unknown / failed never mark the invoice paid.
        pass

    frappe.db.commit()
    return payload


@frappe.whitelist()
def submit_paid_invoice(pos_invoice: str, payment_id: str):
    """Submit only after an APPROVED poll has applied the payment row."""
    payload = _gateway_request("GET", f"/v1/payments/{payment_id}")
    _upsert_attempt(payload)
    if payload.get("status") != "APPROVED":
        frappe.throw(payload.get("cashier_message") or "Card payment is not approved")
    if payload.get("pos_invoice") != pos_invoice:
        frappe.throw("This card payment does not belong to the current invoice")

    _apply_approved_to_invoice(pos_invoice, payload)
    invoice = frappe.get_doc("POS Invoice", pos_invoice)
    if invoice.docstatus == 0:
        invoice.submit()
    frappe.db.commit()
    return {"name": invoice.name, "status": "PAID", "payment": payload}
