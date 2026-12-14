"""Regression and repair verification tests covering TinyFish schema, pipeline, SVG, Gemini, and counters."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from pydantic import BaseModel
from streamlit.testing.v1 import AppTest

from config import AppConfig
from core.discovery_engine import DiscoveryEngine, PIPELINE_STAGES
from core.extraction_engine import ExtractionEngine
from core.llm_client import LLMClient
from core.profile_parser import normalize_profile
from core.tinyagent_engine import (
    INTERNSHIP_PAGE_SCHEMA,
    VERIFICATION_SCHEMA,
    TinyAgentEngine,
)
from core.tinyfish_client import TinyFishCallResult, TinyFishClient, validate_tinyfish_output_schema
from core.tinysearch_engine import CandidateListing
from database.db import DatabaseManager
from ui.icons import get_feature_icon_svg, get_robot_svg
from ui.laptop_workspace import DESKTOP_FEATURES


def test_tinyfish_output_schemas_are_valid_and_preserve_description_field():
    ok_page, err_page = validate_tinyfish_output_schema(INTERNSHIP_PAGE_SCHEMA)
    assert ok_page is True, err_page
    ok_ver, err_ver = validate_tinyfish_output_schema(VERIFICATION_SCHEMA)
    assert ok_ver is True, err_ver

    # Ensure description_excerpt property is preserved while schema-level "description" annotations are absent
    item_props = INTERNSHIP_PAGE_SCHEMA["properties"]["listings"]["items"]["properties"]
    for required_prop in (
        "role_title",
        "company",
        "location",
        "description_excerpt",
        "skills_required",
        "eligibility",
        "graduation_year_requirements",
        "stipend",
        "apply_url",
        "deadline",
        "duration",
        "employment_type",
        "is_open",
        "status_text",
    ):
        assert required_prop in item_props

    bad_schema = {
        "type": "object",
        "properties": {"page_status": {"type": "string", "description": "Not allowed"}},
    }
    ok_bad, msg_bad = validate_tinyfish_output_schema(bad_schema)
    assert ok_bad is False
    assert "description" in msg_bad

    # TinyFishClient must reject invalid schema locally without invoking SDK or retrying
    mock_sdk = MagicMock()
    client = TinyFishClient(api_key="tf_test", max_retries=3, sdk_client=mock_sdk)
    res = client.run_agent(url="https://example.com", goal="Extract", output_schema=bad_schema)
    assert res.ok is False
    assert res.error_code == "INVALID_SCHEMA"
    assert res.retryable is False
    assert mock_sdk.agent.stream.call_count == 0
    assert mock_sdk.agent.run.call_count == 0


def test_greenhouse_lever_and_missing_optional_fields_extraction():
    gh_cand = CandidateListing(
        url="https://job-boards.greenhouse.io/imc/jobs/4941206101",
        title="Software Engineer Intern",
        snippet="IMC Trading internship",
        source_domain="job-boards.greenhouse.io",
        source_type="Official ATS",
        source_reliability="High",
        mode_tag="discover",
    )
    lever_cand = CandidateListing(
        url="https://jobs.lever.co/figma/a1b2c3d4-1234-5678-90ab-cdef12345678",
        title="Security Intern",
        snippet="",
        source_domain="jobs.lever.co",
        source_type="Official ATS",
        source_reliability="High",
        mode_tag="discover",
    )
    bad_cand = CandidateListing(
        url="https://example.com/broken",
        title="404 Not Found",
        snippet="",
        source_domain="example.com",
        source_type="Job Board",
        source_reliability="Standard",
        mode_tag="discover",
    )

    mock_client = MagicMock(spec=TinyFishClient)
    mock_client.run_agent.side_effect = [
        TinyFishCallResult(
            ok=True,
            data={
                "page_status": "accessible",
                "listings": [
                    {
                        "company": "IMC Trading",
                        "role_title": "Software Engineer Intern",
                        "employment_type": "Internship",
                        "location": "Chicago, IL",
                        "skills_required": "Python, C++, Linux",
                        "eligibility": "Pursuing BS/MS in Computer Science graduating in 2027",
                        "graduation_year_requirements": ["2027"],
                        "apply_url": "https://job-boards.greenhouse.io/imc/jobs/4941206101#app",
                        "is_open": True,
                        "description_excerpt": "Work on low-latency systems in Python and C++.",
                    }
                ],
            },
        ),
        # Lever returning JSON string with missing optional stipend/duration/deadline
        TinyFishCallResult(
            ok=True,
            data='{"page_status": "accessible", "listings": [{"company": "Figma", "role_title": "Security Intern", "description_excerpt": "Cloud security internship with Python.", "is_open": true}]}',
        ),
        # Malformed / error page listing
        TinyFishCallResult(
            ok=True,
            data={
                "page_status": "accessible",
                "listings": [
                    {"company": "Broken", "role_title": "404 Not Found", "description_excerpt": "Page not found"},
                    {"company": "BigCorp", "role_title": "Senior Backend Engineer", "employment_type": "Full-time", "description_excerpt": "5+ years experience. Mentor interns."},
                ],
            },
        ),
    ]

    agent = TinyAgentEngine(mock_client, max_workers=1)
    outcomes = agent.visit_candidates([gh_cand, lever_cand, bad_cand], role_hints=["Software Engineer Intern"], max_visits=3)
    listings = ExtractionEngine().extract_from_outcomes(outcomes, search_mode="discover", use_llm_enrichment=False)

    assert len(listings) == 2
    imc = next(x for x in listings if x.company == "IMC Trading")
    assert imc.ats_job_id == "4941206101"
    assert "Python" in imc.skills_required
    assert "2027" in imc.graduation_year_requirements
    assert imc.stipend == "Not stated"
    assert imc.duration == "Not stated"
    assert imc.deadline == "Not stated"

    figma = next(x for x in listings if x.company == "Figma")
    assert figma.ats_job_id == "a1b2c3d4-1234-5678-90ab-cdef12345678"
    assert figma.stipend == "Not stated"
    assert figma.verification_status == "Open"


def test_all_three_discovery_modes_and_stage_diagnostics(tmp_path):
    db = DatabaseManager(tmp_path / "modes.db")
    profile = normalize_profile(
        {
            "id": "prof_modes",
            "profile_name": "Modes Test",
            "degree": "B.Tech Computer Science",
            "graduation_year": 2027,
            "skills": ["Python", "Docker", "FastAPI"],
            "preferred_roles": ["Software Engineering Intern"],
            "preferred_domains": ["Software Development"],
            "preferred_companies": ["Stripe", "Cloudflare", "Anthropic", "https://boards.greenhouse.io/imc"],
            "search_mode": "hybrid",
        }
    )
    db.save_profile(profile)

    for mode in ("discover", "target", "hybrid"):
        tf_client = MagicMock(spec=TinyFishClient)
        tf_client.is_configured = True
        tf_client._sdk_client = None
        tf_client.search.return_value = TinyFishCallResult(
            ok=True,
            data=SimpleNamespace(
                total_results=2,
                results=[
                    SimpleNamespace(
                        position=1,
                        site_name="job-boards.greenhouse.io",
                        title=f"Software Engineering Intern ({mode})",
                        url=f"https://job-boards.greenhouse.io/stripe/jobs/{100 + len(mode)}",
                        snippet="Python FastAPI internship",
                    ),
                    SimpleNamespace(
                        position=2,
                        site_name="jobs.lever.co",
                        title="Failing Listing",
                        url="https://jobs.lever.co/failco/11111111-1111-1111-1111-111111111111",
                        snippet="Software intern",
                    ),
                ],
            ),
        )

        def _agent(*, url, _mode=mode, **kwargs):
            if "failco" in url:
                return TinyFishCallResult(ok=False, error_message="Timeout", error_code="TIMEOUT")
            if not kwargs.get("use_streaming", True):
                return TinyFishCallResult(
                    ok=True,
                    data={"page_available": True, "apply_button_present": True, "verification_status": "Open"},
                )
            return TinyFishCallResult(
                ok=True,
                data={
                    "page_status": "accessible",
                    "listings": [
                        {
                            "company": "Stripe",
                            "role_title": f"Software Engineering Intern ({_mode})",
                            "employment_type": "Internship",
                            "location": "Remote",
                            "skills_required": ["Python", "Docker"],
                            "is_open": True,
                            "description_excerpt": "Build distributed Python services.",
                        }
                    ],
                },
            )

        tf_client.run_agent.side_effect = _agent
        engine = DiscoveryEngine(tinyfish_client=tf_client, db=db)
        res = engine.run_discovery(profile, search_mode=mode, max_queries=4, max_agent_visits=3, verify_top_n=1)
        assert res.ok is True
        assert len(res.listings) >= 1
        assert len(res.stage_diagnostics) == len(PIPELINE_STAGES)
        assert all(d.stage_name == PIPELINE_STAGES[d.stage_index] for d in res.stage_diagnostics)


def test_saved_vs_tracked_counters_and_dashboard_consistency(tmp_path, monkeypatch):
    db_path = tmp_path / "counters.db"
    db = DatabaseManager(db_path)
    prof = db.save_profile(
        normalize_profile(
            {
                "profile_name": "Counter Profile",
                "degree": "B.Tech CS",
                "graduation_year": 2027,
                "skills": ["Python"],
                "preferred_roles": ["Software Intern"],
            }
        )
    )
    from database.models import InternshipListing

    db.upsert_internships(
        [
            InternshipListing(
                id="int_cnt_1",
                company="Stripe",
                role_title="Software Intern",
                source_url="https://boards.greenhouse.io/stripe/jobs/1",
                verification_status="Open",
                match_score=90,
            ),
            InternshipListing(
                id="int_cnt_2",
                company="LeverCo",
                role_title="Backend Intern",
                source_url="https://jobs.lever.co/leverco/12345678-1234-1234-1234-123456789012",
                verification_status="Unverified",
                match_score=78,
            ),
        ]
    )

    # Saving updates Saved count ONLY, not Tracked count
    db.save_internship_for_profile(prof.id, "int_cnt_1")
    assert len(db.list_saved_internships(prof.id)) == 1
    assert len(db.list_applications(prof.id)) == 0

    # Adding to tracker updates Tracked count
    db.upsert_application(profile_id=prof.id, internship_id="int_cnt_2", status="To Apply")
    assert len(db.list_applications(prof.id)) == 1

    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    app_file = Path(__file__).resolve().parent.parent / "app.py"
    at = AppTest.from_file(str(app_file), default_timeout=20)
    at.run()
    assert not at.exception
    laptop_html = "\n".join(m.value for m in at.markdown)
    assert ">2<" in laptop_html  # Discovered = 2
    assert ">1<" in laptop_html  # Verified Open = 1, Saved = 1, Tracked = 1


def test_svg_rendering_all_states_and_no_raw_xml_leak(tmp_path, monkeypatch):
    for state in ("idle", "speaking", "processing", "completed", "feedback"):
        svg = get_robot_svg(state)
        assert svg.startswith("<svg ")
        assert svg.endswith("</svg>")
        assert "\n" not in svg
        assert 'xmlns="http://www.w3.org/2000/svg"' in svg

    for feat in DESKTOP_FEATURES:
        icon = get_feature_icon_svg(feat["key"])
        assert icon.startswith("<svg ")
        assert "\n" not in icon

    # Also verify AppTest stage page renders SVG cleanly and never shows developer placeholder text
    db_path = tmp_path / "svg_ui.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setattr("ui.robot_assistant.ASSETS_ROBOT_LAPTOP_PATH", tmp_path / "missing_robot.png")

    app_file = Path(__file__).resolve().parent.parent / "app.py"
    at = AppTest.from_file(str(app_file), default_timeout=20)
    at.run()
    assert not at.exception
    captions = [str(c.value) for c in at.caption]
    assert not any("assets/robot_laptop.png" in c for c in captions)
    robot_md = [m.value for m in at.markdown if 'class="tf-robot-stage"' in m.value]
    assert len(robot_md) == 1
    assert "\n" not in robot_md[0]
    assert "<svg " in robot_md[0]


def test_gemini_config_fallback_and_email_guidance(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSyMockGeminiKeyValueForTest")
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    cfg = AppConfig()
    assert cfg.has_llm_key is True
    assert cfg.llm_api_key == "AIzaSyMockGeminiKeyValueForTest"

    # Placeholder value must be ignored as unconfigured
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("LLM_API_KEY", "your_llm_api_key_here")
    cfg_ph = AppConfig()
    assert cfg_ph.has_llm_key is False

    # Non-retryable 401 auth error must fail fast without retrying
    class _Ping(BaseModel):
        status: str = "ok"

    class _AuthErr(Exception):
        status_code = 401

    client = LLMClient(api_key="AIzaSyInvalidKey", model="gemini-3.8-flash", provider="gemini", max_retries=3)
    calls = {"n": 0}

    def _boom(**kwargs):
        calls["n"] += 1
        raise _AuthErr("API_KEY_INVALID")

    monkeypatch.setattr(client, "_call_gemini", _boom)
    res = client.generate_structured(operation="ping", system_prompt="s", user_prompt="u", schema=_Ping)
    assert res.ok is False
    assert res.used_fallback is True
    assert calls["n"] == 1
    assert "InvalidKey" not in res.error_message or "LLM API error" in res.error_message

    # Specific missing email fields guidance
    monkeypatch.setenv("EMAIL_PROVIDER", "smtp")
    monkeypatch.setenv("SMTP_HOST", "smtp.gmail.com")
    monkeypatch.delenv("SMTP_USER", raising=False)
    monkeypatch.delenv("SMTP_PASSWORD", raising=False)
    cfg_em = AppConfig()
    assert cfg_em.missing_email_config_fields() == ["SMTP_USER", "SMTP_PASSWORD"]
    assert "SMTP_USER, SMTP_PASSWORD" in cfg_em.email_config_guidance()
