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
            "role_title": "ML Intern (Summer 2027)",
            "skills": ["Python", "C++"],
        }
    ]
    csv_out = export_records_to_csv(records)
    assert '"Acme, ""AI"" Labs & Co."' in csv_out
    json_out = export_records_to_json(records)
    assert "ML Intern (Summer 2027)" in json_out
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
    assert at.session_state["workspace_mode"] == "stage"
    assert at.session_state["current_page"] == "AI Robot Assistant"

    # Expand Laptop Desktop via sidebar
    at.sidebar.radio[0].set_value("Laptop Desktop").run()
    assert not at.exception
    assert at.session_state["workspace_mode"] == "laptop"

    for page_name in (
        "Home Dashboard",
        "Student Profile",
        "Find Internships",
        "Live Search Monitor",
        "Internship Results",
        "Internship Details",
        "Resume Intelligence",
        "Skill Gap Dashboard",
        "Learning Roadmap",
        "Application Tracker",
        "Export & Reports",
        "Settings & API Status",
    ):
        at.sidebar.radio[0].set_value(page_name).run()
        assert not at.exception, f"Exception on page {page_name}: {at.exception}"
        assert at.session_state["current_page"] == page_name

    # Return to AI Robot Assistant
    at.sidebar.radio[0].set_value("AI Robot Assistant").run()
    assert not at.exception
    assert at.session_state["workspace_mode"] == "stage"


def test_no_emojis_or_em_dashes_in_user_facing_code():
    import pathlib
    import re

    root = pathlib.Path(__file__).resolve().parent.parent
    emoji_re = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
    for p in root.rglob("*"):
        if any(part in {".git", "__pycache__", ".pytest_cache", "data", "logs"} for part in p.parts) or not p.is_file():
            continue
        if p.suffix not in {".py", ".md", ".toml"}:
            continue
        txt = p.read_text(encoding="utf-8", errors="replace")
        assert "\u2014" not in txt, f"Em dash found in {p}"
        assert not emoji_re.findall(txt), f"Emoji found in {p}: {emoji_re.findall(txt)}"


def test_styles_enforce_sharp_corners_and_no_gradients():
    styles_path = Path(__file__).resolve().parent.parent / "ui" / "styles.py"
    css_text = styles_path.read_text(encoding="utf-8")
    assert "linear-gradient" not in css_text.lower()
    assert "radial-gradient" not in css_text.lower()
    assert "border-radius: 0px" in css_text


def test_robot_conversational_intake_and_laptop_open(tmp_path, monkeypatch):
    db_path = tmp_path / "robot_flow.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    app_file = Path(__file__).resolve().parent.parent / "app.py"
    at = AppTest.from_file(str(app_file), default_timeout=20)
    at.run()
    assert not at.exception
    assert at.session_state["robot_step"] == 0

    # Step 0 -> Step 1 (profile name, student name, email)
    at.text_input(key="rb_prof_name").set_value("Student Alpha")
    at.text_input(key="rb_full_name").set_value("Aarav Sharma")
    at.text_input(key="rb_email").set_value("aarav@university.edu")
    at.button(key="rb_next_0").click().run()
    assert not at.exception
    assert at.session_state["robot_step"] == 1

    # Step 1 -> Step 2 (degree + university)
    at.selectbox(key="rb_deg_sel").set_value("B.Tech Computer Science")
    at.text_input(key="rb_uni").set_value("IIT Delhi")
    at.button(key="rb_next_1").click().run()
    assert not at.exception
    assert at.session_state["robot_step"] == 2

    # Step 2 -> Step 3 (academic status + grad year)
    at.button(key="rb_next_2").click().run()
    assert not at.exception
    assert at.session_state["robot_step"] == 3

    # Step 3 -> Step 4 (technical skills, programming languages, tools)
    at.multiselect(key="rb_skills_multi").set_value(["Backend Development"])
    at.multiselect(key="rb_prog_langs").set_value(["Python"])
    at.multiselect(key="rb_tools").set_value(["FastAPI", "Docker"])
    at.button(key="rb_next_3").click().run()
    assert not at.exception
    assert at.session_state["robot_step"] == 4

    # Test Back navigation preserves step 4 -> 3 -> 4
    at.button(key="rb_back_4").click().run()
    assert not at.exception
    assert at.session_state["robot_step"] == 3
    at.button(key="rb_next_3").click().run()
    assert not at.exception
    assert at.session_state["robot_step"] == 4

    # Step 4 -> Step 5 (domains + academic interests)
    at.multiselect(key="rb_doms").set_value(["Software Development"])
    at.text_input(key="rb_acad_interests").set_value("Distributed APIs")
    at.button(key="rb_next_4").click().run()
    assert not at.exception
    assert at.session_state["robot_step"] == 5

    # Step 5 -> Step 6 (roles)
    at.multiselect(key="rb_roles_multi").set_value(["Software Engineering Intern"])
    at.button(key="rb_next_5").click().run()
    assert not at.exception
    assert at.session_state["robot_step"] == 6

    # Step 6 -> Step 7 (companies + search mode)
    at.text_input(key="rb_companies").set_value("Cloudflare")
    at.button(key="rb_next_6").click().run()
    assert not at.exception
    assert at.session_state["robot_step"] == 7

    # Step 7 -> Step 8 (locations + work mode)
    at.text_input(key="rb_locs").set_value("Remote")
    at.selectbox(key="rb_wm").set_value("Remote")
    at.button(key="rb_next_7").click().run()
    assert not at.exception
    assert at.session_state["robot_step"] == 8

    # Step 8 -> Step 9 (duration, stipend, additional requirements)
    at.number_input(key="rb_min_dur").set_value(3)
    at.number_input(key="rb_min_stipend").set_value(2000.0)
    at.text_area(key="rb_add_reqs").set_value("Summer 2027 availability")
    at.button(key="rb_next_8").click().run()
    assert not at.exception
    assert at.session_state["robot_step"] == 9

    # Save profile from Review stage
    at.button(key="rb_save_only").click().run()
    assert not at.exception
    assert at.session_state["robot_state"] == "completed"

    # Open Full-Screen Laptop Dashboard from button
    at.button(key="rb_open_laptop_after").click().run()
    assert not at.exception
    assert at.session_state["workspace_mode"] == "laptop"
    assert at.session_state["laptop_active_feature"] == "Internship Results"

    # Switch to Saved Internships and Return to AI Robot Assistant
    at.button(key="lt_open_saved").click().run()
    assert not at.exception
    assert at.session_state["laptop_active_feature"] == "Saved Internships"

    at.button(key="lt_return_robot").click().run()
    assert not at.exception
    assert at.session_state["workspace_mode"] == "stage"
