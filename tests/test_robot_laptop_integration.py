"""Comprehensive integration tests for Robot onboarding, Laptop OS workspace, TinyFish mocking, and deployment."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
from streamlit.testing.v1 import AppTest
from tinyfish import RateLimitError

from config import AppConfig
from core.discovery_engine import DiscoveryEngine
from core.profile_parser import normalize_profile
from core.tinyfish_client import TinyFishCallResult, TinyFishClient
from database.db import DatabaseManager


def test_robot_validation_and_saved_profile_loading(tmp_path, monkeypatch):
    db_path = tmp_path / "robot_val.db"
    db = DatabaseManager(db_path)
    prof = db.save_profile(
        normalize_profile(
            {
                "profile_name": "Saved Cyber Profile",
                "full_name": "Riya Verma",
                "email": "riya@university.edu",
                "degree": "B.Tech Cybersecurity",
                "graduation_year": 2027,
                "skills": ["Python", "Linux", "Wireshark", "SIEM"],
                "preferred_roles": ["Cybersecurity Intern"],
                "preferred_domains": ["Cybersecurity"],
                "preferred_locations": ["Remote"],
                "work_mode": "Remote",
                "min_duration_months": 3,
                "min_stipend": 2500.0,
                "additional_experience": (
                    "Academic Status: Undergraduate Student | Institution: NIT Trichy | "
                    "Academic Interests: Threat Hunting | Additional Requirements: Summer 2027"
                ),
            }
        )
    )

    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    app_file = Path(__file__).resolve().parent.parent / "app.py"
    at = AppTest.from_file(str(app_file), default_timeout=20)
    at.run()
    assert not at.exception
    # Complete saved profile starts at Review step
    assert at.session_state["robot_step"] == 9
    assert at.session_state["robot_answers"]["university"] == "NIT Trichy"
    assert at.session_state["robot_answers"]["academic_interests"] == "Threat Hunting"
    assert at.session_state["robot_answers"]["min_duration_months"] == 3

    # Restart guided questions and verify validation on empty profile name
    at.button(key="rb_restart").click().run()
    assert at.session_state["robot_step"] == 0
    at.text_input(key="rb_prof_name").set_value("")
    at.button(key="rb_next_0").click().run()
    assert at.session_state["robot_step"] == 0
    assert any("profile label" in str(e.value).lower() for e in at.error)

    # Load saved profile & jump back to review
    at.button(key="rb_load_saved").click().run()
    assert at.session_state["robot_step"] == 9
    assert at.session_state["robot_state"] == "feedback"
    assert prof.id == db.get_active_profile().id


def test_robot_confirm_and_run_mocked_tinyfish_discovery(tmp_path, monkeypatch):
    db_path = tmp_path / "robot_tf.db"
    db = DatabaseManager(db_path)
    db.save_profile(
        normalize_profile(
            {
                "profile_name": "Mock TF Profile",
                "degree": "B.Tech Computer Science",
                "graduation_year": 2027,
                "skills": ["Python", "FastAPI"],
                "preferred_roles": ["Backend Engineering Intern"],
                "preferred_domains": ["Software Development"],
                "search_mode": "discover",
            }
        )
    )

    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("TINYFISH_API_KEY", "sk-tinyfish-mock-test-key")

    def _fake_search(self, query, **kwargs):
        return TinyFishCallResult(
            ok=True,
            data=SimpleNamespace(
                total_results=1,
                results=[
                    SimpleNamespace(
                        position=1,
                        site_name="boards.greenhouse.io",
                        title="Backend Engineering Intern",
                        url="https://boards.greenhouse.io/mockco/jobs/777",
                        snippet="Python FastAPI internship",
                    )
                ],
            ),
        )

    def _fake_run_agent(self, *, url, **kwargs):
        if kwargs.get("use_streaming", True):
            return TinyFishCallResult(
                ok=True,
                data={
                    "page_status": "accessible",
                    "listings": [
                        {
                            "company": "MockCo",
                            "role_title": "Backend Engineering Intern",
                            "employment_type": "Internship",
                            "location": "Remote",
                            "work_mode": "Remote",
                            "duration": "3 months",
                            "stipend": "$3000/month",
                            "eligibility": "B.Tech CS students graduating in 2027",
                            "degree_requirements": ["Bachelor's"],
                            "graduation_year_requirements": ["2027"],
                            "skills_required": ["Python", "FastAPI"],
                            "preferred_skills": ["Docker"],
                            "deadline": "2027-03-01",
                            "apply_url": "https://boards.greenhouse.io/mockco/jobs/777",
                            "is_open": True,
                            "description_excerpt": "Build Python FastAPI services.",
                        }
                    ],
                },
            )
        return TinyFishCallResult(
            ok=True,
            data={"page_available": True, "apply_button_present": True, "verification_status": "Open"},
        )

    def _fake_fetch_contents(self, urls, **kwargs):
        return TinyFishCallResult(
            ok=True,
            data=SimpleNamespace(
                results=[
                    SimpleNamespace(
                        url=urls[0],
                        final_url=urls[0],
                        title="Backend Engineering Intern",
                        text="",
                        links=[],
                    )
                ],
                errors=[],
            ),
        )

    monkeypatch.setattr(TinyFishClient, "search", _fake_search)
    monkeypatch.setattr(TinyFishClient, "fetch_contents", _fake_fetch_contents)
    monkeypatch.setattr(TinyFishClient, "run_agent", _fake_run_agent)

    app_file = Path(__file__).resolve().parent.parent / "app.py"
    at = AppTest.from_file(str(app_file), default_timeout=20)
    at.run()
    assert not at.exception
    assert at.session_state["robot_step"] == 9

    at.button(key="rb_confirm_run").click().run()
    assert not at.exception
    assert at.session_state["robot_state"] == "completed"
    assert len(db.list_internships()) == 1
    assert db.list_internships()[0].company == "Mockco" or db.list_internships()[0].company == "MockCo"

    # Open laptop results via post-discovery button
    at.button(key="rb_open_laptop_after").click().run()
    assert not at.exception
    assert at.session_state["workspace_mode"] == "laptop"
    assert at.session_state["laptop_active_feature"] == "Internship Results"

    # Switch module via desktop rail to Home Dashboard and back to Laptop Desktop
    at.button(key="rail_Home Dashboard").click().run()
    assert not at.exception
    assert at.session_state["laptop_active_feature"] == "Home Dashboard"

    at.button(key="lt_back_desktop").click().run()
    assert not at.exception
    assert at.session_state["laptop_active_feature"] is None


def test_laptop_preview_expand_and_empty_tinyfish_handling(tmp_path, monkeypatch):
    db_path = tmp_path / "laptop_open.db"
    db = DatabaseManager(db_path)
    profile = db.save_profile(
        normalize_profile(
            {
                "profile_name": "Empty Search Profile",
                "degree": "B.Tech CS",
                "graduation_year": 2027,
                "skills": ["Python"],
                "preferred_roles": ["Software Intern"],
                "search_mode": "discover",
            }
        )
    )

    # Test empty results from TinyFish
    tf_client = MagicMock(spec=TinyFishClient)
    tf_client.is_configured = True
    tf_client._sdk_client = None
    tf_client.search.return_value = TinyFishCallResult(ok=True, data=SimpleNamespace(total_results=0, results=[]))

    engine = DiscoveryEngine(tinyfish_client=tf_client, db=db)
    empty_res = engine.run_discovery(profile, search_mode="discover", max_queries=1)
    assert empty_res.listings == []
    assert empty_res.tasks_succeeded == 1

    # Test Streamlit landing laptop expand button directly
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    app_file = Path(__file__).resolve().parent.parent / "app.py"
    at = AppTest.from_file(str(app_file), default_timeout=20)
    at.run()
    assert not at.exception
    at.button(key="laptop_expand_btn").click().run()
    assert not at.exception
    assert at.session_state["workspace_mode"] == "laptop"


def test_tinyfish_transient_rate_limit_retries_and_succeeds(tmp_path, monkeypatch):
    db = DatabaseManager(tmp_path / "retry.db")
    mock_sdk = MagicMock()
    req = httpx.Request("POST", "https://api.search.tinyfish.ai/search")
    resp = httpx.Response(429, json={"error": {"message": "Slow down"}}, headers={"Retry-After": "0.5"}, request=req)

    monkeypatch.setattr("time.sleep", lambda *_a, **_kw: None)
    mock_sdk.search.query.side_effect = [
        RateLimitError("Rate limit", response=resp),
        SimpleNamespace(query="python intern", total_results=0, results=[]),
    ]

    client = TinyFishClient(api_key="tf_test", max_retries=2, db=db, sdk_client=mock_sdk)
    res = client.search("python intern")
    assert res.ok is True
    assert mock_sdk.search.query.call_count == 2


def test_deployment_config_and_requirements():
    root = Path(__file__).resolve().parent.parent
    req_text = (root / "requirements.txt").read_text(encoding="utf-8")
    for pkg in ("streamlit", "tinyfish", "google-genai", "openai", "pandas", "plotly", "pydantic", "pytest"):
        assert pkg in req_text
    cfg = AppConfig()
    assert cfg.tinyfish_base_url.startswith("https://")
    assert cfg.max_concurrent_agents >= 1
