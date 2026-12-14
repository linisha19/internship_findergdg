"""Tests for TinyFishClient, TinyFetchEngine, connection/extraction helpers, error classification, and LLMClient."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest
from pydantic import BaseModel
from tinyfish import (
    APIConnectionError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    CompleteEvent,
    EventType,
    InternalServerError,
    PaymentRequiredError,
    PermissionDeniedError,
    ProgressEvent,
    RateLimitError,
    RunStatus,
    StartedEvent,
    TinyFish,
)

from config import get_config
from core.llm_client import LLMClient
from core.tinyagent_engine import INTERNSHIP_PAGE_SCHEMA, TinyAgentEngine
from core.tinyfetch_engine import TinyFetchEngine
from core.tinyfish_client import (
    TINYFISH_FETCH_ENDPOINT,
    TINYFISH_SEARCH_ENDPOINT,
    TinyFishClient,
    test_tinyfish_connection as run_connection_test,
    test_tinyfish_extraction as run_extraction_test,
    validate_tinyfish_output_schema,
)
from core.tinysearch_engine import CandidateListing, normalize_candidate_url
from database.db import DatabaseManager


def _make_httpx_response(
    status_code: int,
    payload: dict,
    headers: dict | None = None,
    url: str = "https://api.search.tinyfish.ai/",
) -> httpx.Response:
    req = httpx.Request("POST", url)
    return httpx.Response(status_code=status_code, json=payload, headers=headers or {}, request=req)


def test_tinyfish_sdk_headers_and_endpoints():
    sdk = TinyFish(api_key="sk-tinyfish-unit-test-key", base_url=None, max_retries=0)
    headers = sdk._build_default_headers()
    assert headers["X-API-Key"] == "sk-tinyfish-unit-test-key"
    assert headers["Content-Type"] == "application/json"
    assert sdk.product_url("search").startswith(TINYFISH_SEARCH_ENDPOINT)
    assert sdk.product_url("fetch").startswith(TINYFISH_FETCH_ENDPOINT)


def test_tinyfish_auth_success_via_search_and_connection_helper(tmp_path):
    db = DatabaseManager(tmp_path / "api.db")
    mock_sdk = MagicMock()
    mock_sdk.search.query.return_value = SimpleNamespace(
        query="internship",
        total_results=1,
        results=[SimpleNamespace(position=1, site_name="greenhouse.io", title="Intern", url="https://boards.greenhouse.io/a/jobs/1", snippet="Intern")],
    )
    mock_sdk.wallet.get.return_value = SimpleNamespace(model_dump=lambda mode="json": {"available_balance": "36"})
    client = TinyFishClient(api_key="tf_test_key", db=db, sdk_client=mock_sdk)

    res = client.test_connection()
    assert res.ok is True
    assert res.data["authenticated"] is True
    assert res.data["endpoint"] == TINYFISH_SEARCH_ENDPOINT
    assert res.data["agent_tested"] is False

    summary = run_connection_test(db=db, client=client)
    assert summary["ok"] is True
    assert summary["api_key_configured"] == "Yes"
    assert summary["authentication"] == "Valid"
    assert summary["api_connectivity"] == "Connected"
    assert summary["agent_tested"] is False
    assert summary["error_category"] == ""
    logs = db.list_api_logs()
    assert len(logs) >= 1
    assert logs[0]["status"] == "success"


def test_tinyfish_auth_failure_and_secret_redaction(tmp_path):
    db = DatabaseManager(tmp_path / "api.db")
    mock_sdk = MagicMock()
    resp = _make_httpx_response(401, {"error": {"message": "Invalid X-API-Key sk-tinyfish-SECRETVALUE12345"}})
    mock_sdk.search.query.side_effect = AuthenticationError("Invalid key", response=resp)

    client = TinyFishClient(api_key="sk-tinyfish-SECRETVALUE12345", db=db, sdk_client=mock_sdk)
    summary = run_connection_test(db=db, client=client)
    assert summary["ok"] is False
    assert summary["api_key_configured"] == "Yes"
    assert summary["authentication"] == "Invalid"
    assert summary["api_connectivity"] == "Failed"
    assert summary["error_category"] == "AUTH_ERROR"
    assert "SECRETVALUE12345" not in summary["safe_error_message"]


def test_tinyfish_http_and_network_error_classification_and_no_permission_retry(tmp_path, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda *_a, **_kw: None)
    db = DatabaseManager(tmp_path / "errs.db")

    # 403 PermissionDenied -> not retried
    mock_403 = MagicMock()
    resp_403 = _make_httpx_response(403, {"error": {"message": "Permission denied"}})
    mock_403.agent.stream.side_effect = PermissionDeniedError("Permission denied", response=resp_403)
    c403 = TinyFishClient(api_key="tf_test", max_retries=3, db=db, sdk_client=mock_403)
    r403 = c403.run_agent(url="https://example.com/job", goal="Extract", use_streaming=True)
    assert r403.ok is False
    assert r403.error_code == "PERMISSION_DENIED"
    assert r403.http_status == 403
    assert r403.retryable is False
    assert mock_403.agent.stream.call_count == 1

    # 402 PaymentRequired -> not retried
    mock_402 = MagicMock()
    resp_402 = _make_httpx_response(402, {"error": {"message": "Insufficient balance"}})
    mock_402.agent.stream.side_effect = PaymentRequiredError("Insufficient balance", response=resp_402)
    c402 = TinyFishClient(api_key="tf_test", max_retries=3, db=db, sdk_client=mock_402)
    r402 = c402.run_agent(url="https://example.com/job", goal="Extract", use_streaming=True)
    assert r402.ok is False
    assert r402.error_code == "PAYMENT_REQUIRED"
    assert r402.http_status == 402
    assert mock_402.agent.stream.call_count == 1

    # 400 BadRequest -> not retried
    mock_400 = MagicMock()
    resp_400 = _make_httpx_response(400, {"error": {"message": "Invalid output_schema"}})
    mock_400.agent.run.side_effect = BadRequestError("Invalid output_schema", response=resp_400)
    c400 = TinyFishClient(api_key="tf_test", max_retries=3, db=db, sdk_client=mock_400)
    r400 = c400.run_agent(url="https://example.com/job", goal="Extract", use_streaming=False)
    assert r400.ok is False
    assert r400.error_code == "BAD_REQUEST"
    assert r400.http_status == 400
    assert mock_400.agent.run.call_count == 1

    # 500 InternalServerError on Search -> retried and classified
    mock_500 = MagicMock()
    resp_500 = _make_httpx_response(500, {"error": {"message": "Upstream error"}})
    mock_500.search.query.side_effect = InternalServerError("Upstream error", response=resp_500)
    c500 = TinyFishClient(api_key="tf_test", max_retries=1, db=db, sdk_client=mock_500)
    r500 = c500.search("python intern")
    assert r500.ok is False
    assert r500.error_code == "SERVER_ERROR"
    assert r500.http_status == 500
    assert mock_500.search.query.call_count == 2

    # Timeout and Connection errors -> classified cleanly
    mock_net = MagicMock()
    req = httpx.Request("GET", TINYFISH_SEARCH_ENDPOINT)
    mock_net.search.query.side_effect = APITimeoutError("Timed out", request=req)
    c_net = TinyFishClient(api_key="tf_test", max_retries=0, db=db, sdk_client=mock_net)
    r_to = c_net.search("python intern")
    assert r_to.ok is False
    assert r_to.error_code == "TIMEOUT"
    assert r_to.http_status == 408

    mock_net.search.query.side_effect = APIConnectionError("DNS error", request=req)
    r_conn = c_net.search("python intern")
    assert r_conn.ok is False
    assert r_conn.error_code == "CONNECTION_ERROR"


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
    assert mock_sdk.search.query.call_count == 1


def test_tinyfish_search_fetch_caching_and_agent_omits_max_steps(tmp_path):
    db = DatabaseManager(tmp_path / "api.db")
    mock_sdk = MagicMock()
    mock_sdk.search.query.return_value = SimpleNamespace(
        query="ai intern",
        total_results=1,
        results=[SimpleNamespace(position=1, site_name="greenhouse.io", title="AI Intern", url="https://boards.greenhouse.io/acme/jobs/1", snippet="Python")],
    )
    mock_sdk.fetch.get_contents.return_value = SimpleNamespace(
        results=[
            SimpleNamespace(
                url="https://boards.greenhouse.io/acme/jobs/1",
                final_url="https://boards.greenhouse.io/acme/jobs/1",
                title="AI Engineering Intern | Acme",
                text="# AI Engineering Intern\nSan Francisco, CA\n### About the Role\nWork on Python, FastAPI, and ML systems for 12 weeks. Apply now.",
                links=["https://boards.greenhouse.io/acme/jobs/1#app"],
                latency_ms=42.0,
            )
        ],
        errors=[],
    )

    events = [
        StartedEvent(type=EventType.STARTED, runId="run_1", timestamp="2026-12-14T00:00:00Z"),
        ProgressEvent(type=EventType.PROGRESS, runId="run_1", purpose="Reading job page", timestamp="2026-12-14T00:00:01Z"),
        CompleteEvent(
            type=EventType.COMPLETE,
            runId="run_1",
            status=RunStatus.COMPLETED,
            timestamp="2026-12-14T00:00:02Z",
            result={"page_status": "accessible", "listings": [{"role_title": "AI Intern", "company": "Acme", "is_open": True}]},
        ),
    ]
    stream_ctx = MagicMock()
    stream_ctx.__enter__.return_value = iter(events)
    stream_ctx.__exit__.return_value = False
    mock_sdk.agent.stream.return_value = stream_ctx

    client = TinyFishClient(api_key="tf_test", db=db, sdk_client=mock_sdk)

    # Search
    s_res = client.search("ai intern")
    assert s_res.ok is True
    assert s_res.metadata["result_count"] == 1

    # Fetch + caching (second call uses cache)
    f1 = client.fetch_contents(["https://boards.greenhouse.io/acme/jobs/1"])
    f2 = client.fetch_contents(["https://boards.greenhouse.io/acme/jobs/1"])
    assert f1.ok is True
    assert f2.ok is True
    assert mock_sdk.fetch.get_contents.call_count == 1
    assert f2.metadata["cache_hits"] == 1

    # Agent stream omits max_steps and agent_config when standard limits are used
    progress_msgs = []
    a_res = client.run_agent(
        url="https://boards.greenhouse.io/acme/jobs/1",
        goal="Extract listing",
        output_schema=INTERNSHIP_PAGE_SCHEMA,
        on_progress=progress_msgs.append,
        use_streaming=True,
    )
    assert a_res.ok is True
    assert a_res.run_id == "run_1"
    assert a_res.steps_taken == 1
    assert progress_msgs == ["Reading job page"]
    call_kwargs = mock_sdk.agent.stream.call_args.kwargs
    assert "max_steps" not in call_kwargs
    assert call_kwargs.get("agent_config") is None


def test_controlled_extraction_helper_validates_all_stages(tmp_path):
    db = DatabaseManager(tmp_path / "ext.db")
    mock_sdk = MagicMock()
    events = [
        StartedEvent(type=EventType.STARTED, runId="run_ctrl_1", timestamp="2026-12-14T00:00:00Z"),
        ProgressEvent(type=EventType.PROGRESS, runId="run_ctrl_1", purpose="Extracting posting", timestamp="2026-12-14T00:00:01Z"),
        CompleteEvent(
            type=EventType.COMPLETE,
            runId="run_ctrl_1",
            status=RunStatus.COMPLETED,
            timestamp="2026-12-14T00:00:02Z",
            result={
                "page_status": "accessible",
                "listings": [
                    {
                        "company": "Verkada",
                        "role_title": "Security Software Engineering Intern 2027",
                        "location": "San Mateo, CA",
                        "skills_required": ["Python", "Linux"],
                        "is_open": True,
                        "description_excerpt": "Build security software systems using Python and Linux.",
                    }
                ],
            },
        ),
    ]
    stream_ctx = MagicMock()
    stream_ctx.__enter__.return_value = iter(events)
    stream_ctx.__exit__.return_value = False
    mock_sdk.agent.stream.return_value = stream_ctx

    client = TinyFishClient(api_key="tf_test", db=db, sdk_client=mock_sdk)
    report = run_extraction_test("https://job-boards.greenhouse.io/verkada/jobs/5213881007", db=db, client=client)
    assert report["ok"] is True
    assert all(report["steps_verified"].values())
    assert len(report["listings"]) == 1
    assert report["listings"][0].company == "Verkada"
    # Ensure agent_config with max_steps was not sent
    assert mock_sdk.agent.stream.call_args.kwargs.get("agent_config") is None


def test_tinyfetch_engine_extracts_static_ats_and_escalates_js_portals(tmp_path):
    db = DatabaseManager(tmp_path / "fetch.db")
    mock_sdk = MagicMock()
    mock_sdk.fetch.get_contents.return_value = SimpleNamespace(
        results=[
            SimpleNamespace(
                url="https://job-boards.greenhouse.io/verkada/jobs/5213881007",
                final_url="https://job-boards.greenhouse.io/verkada/jobs/5213881007",
                title="Security Software Engineering Intern 2027",
                text=(
                    "# Security Software Engineering Intern 2027\n"
                    "Location: San Mateo, CA\n"
                    "Duration: 12 weeks\n"
                    "### About the Role\n"
                    "Join Verkada to build distributed security services in Python, Go, and Linux. "
                    "Currently enrolled BS/MS CS students graduating in 2027. Apply now."
                ),
                links=["https://job-boards.greenhouse.io/verkada/jobs/5213881007#app"],
                latency_ms=55.0,
            ),
            SimpleNamespace(
                url="https://careers.example.com/internships",
                final_url="https://careers.example.com/internships",
                title="Careers",
                text="Please enable JavaScript to view open positions.",
                links=[],
                latency_ms=30.0,
            ),
        ],
        errors=[],
    )
    client = TinyFishClient(api_key="tf_test", db=db, sdk_client=mock_sdk)
    engine = TinyFetchEngine(client)
    c1 = CandidateListing(
        url="https://job-boards.greenhouse.io/verkada/jobs/5213881007",
        title="Security Software Engineering Intern 2027",
        snippet="Intern",
        source_domain="job-boards.greenhouse.io",
        source_type="Official ATS",
        source_reliability="High",
        mode_tag="discover",
    )
    c2 = CandidateListing(
        url="https://careers.example.com/internships",
        title="Example Careers",
        snippet="Career portal",
        source_domain="careers.example.com",
        source_type="Official Career Page",
        source_reliability="High",
        mode_tag="target",
        position=0,
    )
    batch = engine.fetch_candidates([c1, c2])
    assert batch.extracted_via_fetch == 1
    assert batch.escalated_to_agent == 1
    assert batch.agent_candidates[0].url == "https://careers.example.com/internships"
    assert batch.fetch_outcomes[0].extracted_items[0]["role_title"] == "Security Software Engineering Intern 2027"


def test_url_dedup_and_schema_required_validation():
    u1 = normalize_candidate_url("https://boards.greenhouse.io/acme/jobs/123/?utm_source=google#app")
    u2 = normalize_candidate_url("https://boards.greenhouse.io/acme/jobs/123")
    assert u1 == u2

    # Functional query params like gh_jid must remain distinct
    g1 = normalize_candidate_url("https://acme.com/careers?gh_jid=111&utm_medium=social")
    g2 = normalize_candidate_url("https://acme.com/careers?gh_jid=222")
    assert g1 != g2

    bad_req = {
        "type": "object",
        "properties": {"page_status": {"type": "string"}},
        "required": ["nonexistent_field"],
    }
    ok, msg = validate_tinyfish_output_schema(bad_req)
    assert ok is False
    assert "unknown properties" in msg


def test_llm_structured_validation_and_fallback(monkeypatch):
    class SampleSchema(BaseModel):
        status: str
        count: int

    client_no_key = LLMClient(api_key="", model="gemini-3.8-flash", provider="gemini")
    res_missing = client_no_key.generate_structured(
        operation="test", system_prompt="sys", user_prompt="usr", schema=SampleSchema
    )
    assert res_missing.ok is False
    assert res_missing.used_fallback is True

    client = LLMClient(api_key="dummy_llm_key", model="gemini-3.8-flash", provider="gemini", max_retries=0)
    monkeypatch.setattr(client, "_call_gemini", lambda **kw: '```json\n{"status": "ok", "count": 4}\n```')
    res_ok = client.generate_structured(
        operation="test", system_prompt="sys", user_prompt="usr", schema=SampleSchema
    )
    assert res_ok.ok is True
    assert res_ok.data.count == 4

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
    res = run_connection_test(config=cfg)
    assert res["ok"] is True
    assert res["authentication"] == "Valid"
