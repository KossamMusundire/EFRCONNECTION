from xml_codec import (
    audit_fields,
    build_purchase,
    parse_interface,
    sanitize_xml,
    split_interfaces,
)
from status import outcome_from_esocket


SAMPLE_EVENT = """<?xml version="1.0" encoding="UTF-8"?>
<Esp:Interface Version="1" xmlns:Esp="http://www.mosaicsoftware.com/Postilion/eSocket.POS/">
  <Esp:Event TerminalId="CTPTST01" EventId="PROMPT_TRANSACTION_PROCESSING" EventData=""/>
</Esp:Interface>"""

SAMPLE_APPROVE = """<?xml version="1.0" encoding="UTF-8"?>
<Esp:Interface Version="1" xmlns:Esp="http://www.mosaicsoftware.com/Postilion/eSocket.POS/">
  <Esp:Transaction ActionCode="APPROVE" AuthorizationNumber="114600"
    CardProductName="VISA" CurrencyCode="840" MerchantId="MERCH01"
    PanEntryMode="CHIP" ResponseCode="00" RetrievalRefNr="000000059783"
    TerminalId="CTPTST01" TransactionAmount="2500" TransactionId="202608250001"
    Type="PURCHASE"/>
</Esp:Interface>"""

SAMPLE_DECLINE = """<?xml version="1.0" encoding="UTF-8"?>
<Esp:Interface Version="1" xmlns:Esp="http://www.mosaicsoftware.com/Postilion/eSocket.POS/">
  <Esp:Transaction ActionCode="DECLINE" ResponseCode="05"
    TerminalId="CTPTST01" TransactionAmount="2500" TransactionId="202608250002"
    Type="PURCHASE"/>
</Esp:Interface>"""


def test_purchase_xml_matches_successful_test_shape():
    xml = build_purchase(
        terminal_id="CTPTST01",
        transaction_id="262817",
        amount_minor=100,
        currency_code="840",
        version="1",
        namespace="http://www.mosaicsoftware.com/Postilion/eSocket.POS/",
    )
    assert 'Type="PURCHASE"' in xml
    assert 'TerminalId="CTPTST01"' in xml
    assert 'TransactionAmount="100"' in xml
    assert 'TransactionId="262817"' in xml
    assert 'CurrencyCode="840"' in xml


def test_event_is_not_final():
    msg = parse_interface(SAMPLE_EVENT)
    assert msg.kind == "event"
    assert msg.event_id == "PROMPT_TRANSACTION_PROCESSING"
    assert not msg.is_final


def test_approve_is_final_and_maps_fields():
    msg = parse_interface(SAMPLE_APPROVE)
    assert msg.is_final
    assert msg.outcome == "APPROVED"
    fields = audit_fields(msg.attributes)
    assert fields["response_code"] == "00"
    assert fields["action_code"] == "APPROVE"
    assert fields["authorization_number"] == "114600"
    assert fields["retrieval_ref_nr"] == "000000059783"


def test_decline_keeps_invoice_unpaid():
    msg = parse_interface(SAMPLE_DECLINE)
    assert msg.outcome == "DECLINED"


def test_response_code_00_means_approved():
    assert outcome_from_esocket("APPROVE", "00") == "APPROVED"
    assert outcome_from_esocket("DECLINE", "05") == "DECLINED"


def test_split_lifecycle_messages():
    blob = SAMPLE_EVENT + SAMPLE_APPROVE + "<partial"
    docs, rest = split_interfaces(blob)
    assert len(docs) == 2
    assert rest.strip() == "<partial"
    assert parse_interface(docs[0]).kind == "event"
    assert parse_interface(docs[1]).outcome == "APPROVED"


def test_pan_is_redacted():
    raw = '<Esp:Transaction PAN="4111111111111111" ResponseCode="00"/>'
    assert "4111111111111111" not in sanitize_xml(raw)
    assert "REDACTED" in sanitize_xml(raw)
