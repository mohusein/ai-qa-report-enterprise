import pytest
from fastapi import HTTPException

import api.main as api


def test_read_only_dashboard_access_can_be_anonymous(monkeypatch):
    monkeypatch.setattr(api, "DASHBOARD_AUTH_ENABLED", False)
    assert api.require_dashboard_access(x_api_key="", qa_session="") == "anonymous"


def test_dashboard_access_remains_fail_closed_when_enabled(monkeypatch):
    monkeypatch.setattr(api, "DASHBOARD_AUTH_ENABLED", True)
    with pytest.raises(HTTPException) as caught:
        api.require_dashboard_access(x_api_key="", qa_session="")
    assert caught.value.status_code == 401


def test_sensitive_api_dependency_never_accepts_anonymous(monkeypatch):
    monkeypatch.setattr(api, "DASHBOARD_AUTH_ENABLED", False)
    with pytest.raises(HTTPException) as caught:
        api.require_api_key(x_api_key="", qa_session="")
    assert caught.value.status_code == 401


def test_anonymous_identity_cannot_review(monkeypatch):
    monkeypatch.setattr(api, "DASHBOARD_AUTH_ENABLED", False)
    assert api.can_review("anonymous") is False
