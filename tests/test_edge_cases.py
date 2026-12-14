"""Tests for SSRF security, exports (empty/special chars), and Streamlit AppTest session behavior."""

from pathlib import Path

from streamlit.testing.v1 import AppTest

from utils.exporters import export_gap_report_markdown, export_records_to_csv, export_records_to_json
from utils.logger import redact_secrets
from utils.security import validate_external_url


def test_ssrf_and_url_validation():
    for bad_url in (
        "http://localhost:8501",
        "http://127.0.0.1/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://192.168.1.10/login",
        "http://10.0.0.5/",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "",
    ):
        ok, _, _ = validate_external_url(bad_url)
        assert ok is False, f"Expected blocked URL: {bad_url}"

    ok, norm, _ = validate_external_url("https://boards.greenhouse.io/stripe/jobs/123#frag")
    assert ok is True
    assert norm == "https://boards.greenhouse.io/stripe/jobs/123"


def test_secret_redaction():
    msg = "Failed with X-API-Key=sk-tinyfish-1234567890abcdef and api_key: AIzaSyDummySecretValue12345"
    safe = redact_secrets(msg)
    assert "1234567890abcdef" not in safe
    assert "DummySecretValue12345" not in safe


def test_exports_empty_and_special_characters():
    assert export_records_to_csv([]) == ""
    assert "company,role" in export_records_to_csv([], columns=["company", "role"])

    records = [
        {
            "company": 'Acme, "AI" Labs & Co.',
            "role_title": "ML Intern — Summer '27",
            "skills": ["Python", "C++"],
        }
    ]
    csv_out = export_records_to_csv(records)
    assert '"Acme, ""AI"" Labs & Co."' in csv_out
    json_out = export_records_to_json(records)
    assert "ML Intern — Summer '27" in json_out
    assert "No skill gap analysis data" in export_gap_report_markdown({})


def test_config_reads_st_secrets_fallback(monkeypatch):
    import types
    import sys
    import config

    monkeypatch.delenv("TINYFISH_API_KEY", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)

    fake_st = types.SimpleNamespace(secrets={"TINYFISH_API_KEY": "from_st_secrets", "LLM_MODEL": "gemini-3.8-flash"})
    monkeypatch.setitem(sys.modules, "streamlit", fake_st)

    val = config.get_secret_or_env("TINYFISH_API_KEY", "")
    assert val == "from_st_secrets"


def test_streamlit_app_renders_and_navigates(tmp_path, monkeypatch):
    from core.profile_parser import normalize_profile
    from database.db import DatabaseManager
    from database.models import InternshipListing

    db_path = tmp_path / "ui_test.db"
    db = DatabaseManager(db_path)
    prof = db.save_profile(
        normalize_profile(
            {
                "profile_name": "UI Test Profile",
                "degree": "B.Tech CS",
                "graduation_year": 2027,
                "skills": ["Python", "Linux"],
                "preferred_roles": ["Security Intern"],
                "preferred_domains": ["Cybersecurity"],
            }
        )
    )
    db.upsert_internships(
        [
            InternshipListing(
                id="int_ui_1",
                company="TestSec",
                role_title="Security Intern",
                search_mode="hybrid",
                source_type="Official ATS",
                source_domain="boards.greenhouse.io",
                source_url="https://boards.greenhouse.io/testsec/jobs/1",
                skills_required=["Python", "SIEM"],
                preferred_skills=["Docker"],
                match_score=85,
                verification_status="Open",
                eligibility_status="Eligible",
                retrieved_at="2026-12-14T10:00:00+00:00",
                last_verified_at="2026-12-14T10:00:00+00:00",
            )
        ]
    )
    db.save_internship_for_profile(prof.id, "int_ui_1")

    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    app_file = Path(__file__).resolve().parent.parent / "app.py"
    at = AppTest.from_file(str(app_file), default_timeout=20)
    at.run()
    assert not at.exception
    assert at.session_state["current_page"] == "Home Dashboard"

    for page_name in (
        "Student Profile",
        "Find Internships",
        "Live Search Monitor",
        "Internship Results",
        "Internship Details",
        "Resume Intelligence",
        "Skill Gap & Roadmap",
        "Application Tracker",
        "Export & Reports",
        "Settings & API Status",
    ):
        at.sidebar.radio[0].set_value(page_name).run()
        assert not at.exception, f"Exception on page {page_name}: {at.exception}"
        assert at.session_state["current_page"] == page_name
