from pathlib import Path

from config import Settings
from service import PaymentService
from store import PaymentStore


def _settings(tmp_path: Path, mock: bool = True) -> Settings:
    return Settings(
        gateway_host="127.0.0.1",
        gateway_port=5000,
        api_key="test-key",
        esocket_host="127.0.0.1",
        esocket_port=15000,
        terminal_id="CTPTST01",
        currency_code="840",
        interface_version="1",
        namespace="http://www.mosaicsoftware.com/Postilion/eSocket.POS/",
        purchase_timeout_seconds=2,
        connect_timeout_seconds=1,
        amount_minor_units=100,
        mock=mock,
        sqlite_path=tmp_path / "t.db",
    )


def test_invoice_maps_to_transaction_id(tmp_path):
    svc = PaymentService(_settings(tmp_path), PaymentStore(tmp_path / "t.db"))
    first = svc.start_payment(pos_invoice="POS-INV-00045", amount=25.00)
    assert first["pos_invoice"] == "POS-INV-00045"
    assert first["transaction_id"].isdigit()
    assert len(first["transaction_id"]) == 12
    # Wait for mock thread
    import time

    for _ in range(20):
        got = svc.get_payment(first["payment_id"])
        if got["status"] in {"APPROVED", "DECLINED", "UNKNOWN", "FAILED"}:
            break
        time.sleep(0.05)
    assert got["status"] == "APPROVED"
    assert got["authorization_number"] == "114600"
    assert got["retrieval_ref_nr"] == "000000059783"


def test_decline_does_not_look_like_paid(tmp_path):
    svc = PaymentService(_settings(tmp_path), PaymentStore(tmp_path / "t.db"))
    started = svc.start_payment(pos_invoice="POS-INV-00046", amount=13.13)
    import time

    for _ in range(20):
        got = svc.get_payment(started["payment_id"])
        if got["status"] != "PROCESSING":
            break
        time.sleep(0.05)
    assert got["status"] == "DECLINED"
    assert "declined" in got["cashier_message"].lower()


def test_unknown_blocks_retry(tmp_path):
    svc = PaymentService(_settings(tmp_path), PaymentStore(tmp_path / "t.db"))
    first = svc.start_payment(pos_invoice="POS-INV-00047", amount=99.99)
    import time

    for _ in range(20):
        got = svc.get_payment(first["payment_id"])
        if got["status"] == "UNKNOWN":
            break
        time.sleep(0.05)
    assert got["status"] == "UNKNOWN"
    retry = svc.start_payment(pos_invoice="POS-INV-00047", amount=99.99)
    assert retry["payment_id"] == first["payment_id"]
    assert retry["status"] == "UNKNOWN"


def test_approved_invoice_is_not_charged_again(tmp_path):
    svc = PaymentService(_settings(tmp_path), PaymentStore(tmp_path / "t.db"))
    first = svc.start_payment(pos_invoice="POS-INV-00048", amount=25.00)
    import time

    for _ in range(20):
        if svc.get_payment(first["payment_id"])["status"] == "APPROVED":
            break
        time.sleep(0.05)
    second = svc.start_payment(pos_invoice="POS-INV-00048", amount=25.00)
    assert second["payment_id"] == first["payment_id"]
    assert second["status"] == "APPROVED"
