import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).parents[1] / "scripts" / "discover_ytel_idr_fields.py"
SPEC = importlib.util.spec_from_file_location("ytel_discovery", SCRIPT)
discovery = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(discovery)


def test_redacts_sensitive_values_recursively():
    result = discovery.redact({"leadId": "12345", "nested": {"phone_number": "6025550100"},
                               "campaign": "IDR", "agentName": "Jane Doe"})
    assert result["leadId"].startswith("[REDACTED:")
    assert result["nested"]["phone_number"].startswith("[REDACTED:")
    assert result["agentName"].startswith("[REDACTED:")
    assert result["campaign"].startswith("[REDACTED:")


def test_requires_exact_lead_id_field_match():
    assert discovery.response_contains_lead({"payload": [{"leadId": 12345}]}, "12345")
    assert not discovery.response_contains_lead({"payload": [{"callId": "12345"}]}, "12345")
    assert not discovery.response_contains_lead({"payload": [{"leadId": 99999}]}, "12345")


def test_client_builds_get_request_only(monkeypatch):
    captured = {}
    class Response:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *_): return None
        def read(self): return b'{"payload": []}'
    def fake_open(request, timeout):
        captured.update(method=request.get_method(), url=request.full_url, timeout=timeout)
        return Response()
    monkeypatch.setattr(discovery, "urlopen", fake_open)
    client = discovery.ReadOnlyYtelClient("https://api.ytel.com", "secret", 12)
    client.get("/api/v4/logs/call/", {"leadId": "123"})
    assert captured["method"] == "GET"
    assert "leadId=123" in captured["url"]
    assert captured["timeout"] == 12
