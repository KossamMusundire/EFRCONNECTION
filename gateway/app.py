"""HTTPS-facing adapter. Speaks JSON to ERPNext, XML/TCP only to eSocket on the LAN."""

from __future__ import annotations

import logging
import secrets
from functools import wraps

from flask import Flask, g, jsonify, request

from config import Settings, load_settings
from service import PaymentService
from store import PaymentStore

log = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> Flask:
    settings = settings or load_settings()
    app = Flask(__name__)
    app.config["SETTINGS"] = settings
    store = PaymentStore(settings.sqlite_path)
    service = PaymentService(settings, store)
    app.config["SERVICE"] = service

    def require_api_key(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            expected = settings.api_key
            if not expected:
                return jsonify({"error": "Gateway API key is not configured"}), 500
            header = request.headers.get("Authorization", "")
            token = ""
            if header.startswith("Bearer "):
                token = header[7:].strip()
            if not token:
                token = request.headers.get("X-Api-Key", "").strip()
            if not token or not secrets.compare_digest(token, expected):
                return jsonify({"error": "Unauthorized"}), 401
            g.service = service
            return fn(*args, **kwargs)

        return wrapper

    @app.get("/health")
    def health():
        return {
            "ok": True,
            "terminal_id": settings.terminal_id,
            "mock": settings.mock,
        }

    @app.post("/v1/payments")
    @require_api_key
    def start_payment():
        body = request.get_json(silent=True) or {}
        pos_invoice = str(body.get("pos_invoice") or "").strip()
        amount = body.get("amount")
        if not pos_invoice:
            return jsonify({"error": "pos_invoice is required"}), 400
        try:
            amount_f = float(amount)
        except (TypeError, ValueError):
            return jsonify({"error": "amount must be a number, e.g. 25.00"}), 400
        if amount_f <= 0:
            return jsonify({"error": "amount must be greater than zero"}), 400
        payload = service.start_payment(
            pos_invoice=pos_invoice,
            amount=amount_f,
            terminal_id=body.get("terminal_id"),
            idempotency_key=(body.get("idempotency_key") or None),
        )
        return jsonify(payload), 202

    @app.get("/v1/payments/<payment_id>")
    @require_api_key
    def get_payment(payment_id: str):
        payload = service.get_payment(payment_id)
        if not payload:
            return jsonify({"error": "Payment not found"}), 404
        return jsonify(payload)

    @app.get("/v1/invoices/<path:pos_invoice>/payment")
    @require_api_key
    def get_by_invoice(pos_invoice: str):
        payload = service.get_by_invoice(pos_invoice)
        if not payload:
            return jsonify({"error": "Payment not found"}), 404
        return jsonify(payload)

    return app


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    settings = load_settings()
    app = create_app(settings)
    try:
        from waitress import serve
    except ImportError:
        app.run(host=settings.gateway_host, port=settings.gateway_port)
        return
    log.info(
        "Verifone gateway listening on %s:%s (eSocket %s:%s terminal %s)",
        settings.gateway_host,
        settings.gateway_port,
        settings.esocket_host,
        settings.esocket_port,
        settings.terminal_id,
    )
    serve(app, host=settings.gateway_host, port=settings.gateway_port)


if __name__ == "__main__":
    main()
