"""Tests for TinyFishClient, LLMClient, failure handling, and opt-in live integration."""

from __future__ import annotations

import os
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest
from pydantic import BaseModel
from tinyfish import AuthenticationError, CompleteEvent, EventType, ProgressEvent, RateLimitError, RunStatus, StartedEvent

from config import get_config
from core.llm_client import LLMClient
from core.tinyfish_client import TinyFishClient
from database.db import DatabaseManager


def _make_httpx_response(status_code: int, payload: dict, headers: dict | None = None) -> httpx.Response:
    req = httpx.Request("GET", "https://agent.tinyfish.ai/v1/wallet")
    return httpx.Response(status_code=status_code, json=payload, headers=headers or {}, request=req)


def test_tinyfish_auth_success(tmp_path):
    db = DatabaseManager(tmp_path / "api.db")
    mock_sdk = MagicMock()
    mock_sdk.wallet.get.return_value = SimpleNamespace(model_dump=lambda mode="json": {"available_balance": "36"})
    client = TinyFishClient(api_key="tf_test_key", db=db, sdk_client=mock_sdk)

    res = client.test_connection()
    assert res.ok is True
    assert res.data["authenticated"] is True
    logs = db.list_api_logs()
    assert len(logs) == 1
    assert logs[0]["status"] == "success"


def test_tinyfish_auth_failure_and_secret_redaction(tmp_path):
    db = DatabaseManager(tmp_path / "api.db")
    mock_sdk = MagicMock()
    resp = _make_httpx_response(401, {"error": {"message": "Invalid X-API-Key sk-tinyfish-SECRETVALUE12345"}})
    mock_sdk.wallet.get.side_effect = AuthenticationError("Invalid key", response=resp)

    client = TinyFishClient(api_key="sk-tinyfish-SECRETVALUE12345", db=db, sdk_client=mock_sdk)
    res = client.test_connection()
    assert res.ok is False
    assert res.error_code == "AUTH_ERROR"
    assert "SECRETVALUE12345" not in res.error_message


def test_tinyfish_free_allowance_exhausted_not_retried(tmp_path):
    db = DatabaseManager(tmp_path / "api.db")
    mock_sdk = MagicMock()
    resp = _make_httpx_response(
        429,
        {"error": {"message": "Daily allowance exhausted", "details": {"reason": "free_allowance_exhausted"}}},
    )
    mock_sdk.search.query.side_effect = RateLimitError("Rate limit", response=resp)

    client = TinyFishClient(api_key="tf_test", max_retries=3, db=db, sdk_client=mock_sdk)
    res = client.search("python intern")
    assert res.ok is False
    assert res.error_code == "FREE_ALLOWANCE_EXHAUSTED"
    assert mock_sdk.search.query.call_count == 1  # No futile retry loop


def test_tinyfish_search_and_agent_stream(tmp_path):
    db = DatabaseManager(tmp_path / "api.db")
    mock_sdk = MagicMock()
    mock_sdk.search.query.return_value = SimpleNamespace(
        query="ai intern",
        total_results=1,
        results=[SimpleNamespace(position=1, site_name="greenhouse.io", title="AI Intern", url="https://boards.greenhouse.io/acme/jobs/1", snippet="Python")],
    )

    events = [
        StartedEvent(type=EventType.STARTED, runId="run_1", timestamp="2026-12-14T00:00:00Z"),
        ProgressEvent(type=EventType.PROGRESS, runId="run_1", purpose="Reading job page", timestamp="2026-12-14T00:00:01Z"),
        CompleteEvent(
            type=EventType.COMPLETE,
            runId="run_1",
            status=RunStatus.COMPLETED,
            timestamp="2026-12-14T00:00:02Z",
            result={"listings": [{"role_title": "AI Intern", "company": "Acme"}]},
        ),
    ]
    stream_ctx = MagicMock()
    stream_ctx.__enter__.return_value = iter(events)
    stream_ctx.__exit__.return_value = False
    mock_sdk.agent.stream.return_value = stream_ctx

    client = TinyFishClient(api_key="tf_test", db=db, sdk_client=mock_sdk)
    s_res = client.search("ai intern")
    assert s_res.ok is True
    assert s_res.metadata["result_count"] == 1

    progress_msgs = []
    a_res = client.run_agent(
        url="https://boards.greenhouse.io/acme/jobs/1",
        goal="Extract listing",
        on_progress=progress_msgs.append,
        use_streaming=True,
    )
    assert a_res.ok is True
    assert a_res.run_id == "run_1"
    assert a_res.steps_taken == 1
    assert progress_msgs == ["Reading job page"]


def test_llm_structured_validation_and_fallback(monkeypatch):
    class SampleSchema(BaseModel):
        status: str
        count: int

    # Missing key -> clean deterministic fallback flag
    client_no_key = LLMClient(api_key="", model="gemini-3.8-flash", provider="gemini")
    res_missing = client_no_key.generate_structured(
        operation="test", system_prompt="sys", user_prompt="usr", schema=SampleSchema
    )
    assert res_missing.ok is False
    assert res_missing.used_fallback is True

    # Valid structured JSON parsed & validated
    client = LLMClient(api_key="dummy_llm_key", model="gemini-3.8-flash", provider="gemini", max_retries=0)
    monkeypatch.setattr(client, "_call_gemini", lambda **kw: '```json\n{"status": "ok", "count": 4}\n```')
    res_ok = client.generate_structured(
        operation="test", system_prompt="sys", user_prompt="usr", schema=SampleSchema
    )
    assert res_ok.ok is True
    assert res_ok.data.count == 4

    # Malformed JSON -> graceful failure with fallback signal
    monkeypatch.setattr(client, "_call_gemini", lambda **kw: "not valid json at all")
    res_bad = client.generate_structured(
        operation="test", system_prompt="sys", user_prompt="usr", schema=SampleSchema
    )
    assert res_bad.ok is False
    assert res_bad.used_fallback is True


@pytest.mark.integration
def test_live_tinyfish_connection_integration():
    """Real TinyFish API connectivity test (skipped unless explicitly run with `-m integration`)."""
    cfg = get_config()
    if not cfg.has_tinyfish_key:
        pytest.skip("TINYFISH_API_KEY not configured")
    client = TinyFishClient(config=cfg)
    res = client.test_connection()
    assert res.ok is True
    assert res.data.get("authenticated") is True
