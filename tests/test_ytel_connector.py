import io
from datetime import date

import pytest

import ingestion.ytel_connector as connector_module
from ingestion.ytel_connector import YtelRecordingConnector, _records, _validated_records


def test_records_accepts_nested_ytel_payload():
    assert _records({"data": {"records": [{"recordingSid": "r1"}]}}) == [{"recordingSid": "r1"}]
    assert _records({"status": True, "payload": [{"recordingSid": "r2"}]}) == [{"recordingSid": "r2"}]


def test_ytel_error_envelope_is_not_silently_treated_as_empty():
    with pytest.raises(RuntimeError, match="403.*Authentication Error"):
        _validated_records({
            "status": False,
            "payload": [],
            "error": [{"code": "403", "message": "Authentication Error"}],
        }, "/api/v4/logs/recording/")


def test_discovery_keeps_only_approved_idr_agents(monkeypatch):
    connector = YtelRecordingConnector(token="secret", idr_agents=("idr-agent",))
    monkeypatch.setattr(connector, "discover_call_contexts", lambda day: {})
    payload = b'''{"data":[
      {"recordingSid":"r1","callSid":"c1","recordingUrl":"https://audio.example/r1.mp3","webrtcUsername":"IDR-Agent","recordingDate":1786406400000,"duration":60},
      {"recordingSid":"r2","recordingUrl":"https://audio.example/r2.mp3","webrtcUsername":"other"}
    ]}'''
    monkeypatch.setattr(connector, "_open", lambda url, method="GET": io.BytesIO(payload))

    found = connector.discover_date(date(2026, 8, 11))

    assert len(found) == 1
    assert found[0].recording_sid == "r1"
    assert found[0].agent_username == "IDR-Agent"
    assert found[0].filename == "ytel-r1.mp3"


def test_call_context_marks_answered_inbound_queue_as_received_transfer(monkeypatch):
    connector = YtelRecordingConnector(token="secret", idr_agents=("agent-id",))
    payload = b'''{"payload":[{
      "callSid":"c1","direction":"inbound","type":"sip","webrtcUsername":"agent-id",
      "callEvents":[{"event":"queue"},{"event":"talk"},{"event":"complete"}]
    },{
      "callSid":"c2","direction":"inbound","type":"sip","webrtcUsername":"agent-id",
      "callEvents":[{"event":"queue"},{"event":"complete"}]
    }]}'''
    monkeypatch.setattr(connector, "_open", lambda url, method="GET": io.BytesIO(payload))

    contexts = connector.discover_call_contexts(date(2026, 8, 11))

    assert contexts["c1"]["inbound_answered"] is True
    assert contexts["c1"]["transfer_received"] is True
    assert contexts["c2"]["inbound_answered"] is False
    assert contexts["c2"]["transfer_received"] is False
