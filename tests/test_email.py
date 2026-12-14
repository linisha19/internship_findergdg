"""Tests for real email delivery, validation, explicit consent, and HTML template generation."""

from unittest.mock import MagicMock

from core.email_service import EmailService, build_results_email_content, is_valid_recipient_email
from core.profile_parser import normalize_profile
from database.db import DatabaseManager
from database.models import InternshipListing


def _sample_data():
    profile = normalize_profile(
        {
            "id": "prof_em",
            "profile_name": "Email Test",
            "full_name": "Aarav Patel",
            "degree": "B.Tech Computer Science",
            "graduation_year": 2027,
            "skills": ["Python", "FastAPI"],
            "preferred_roles": ["Backend Intern"],
        }
    )
    listings = [
        InternshipListing(
            id="int_em_1",
            company="CloudScale",
            role_title="Backend Engineering Intern",
            location="Remote",
            work_mode="Remote",
            duration="3 months",
            stipend="$3500/month",
            deadline="2027-02-15",
            match_score=91,
            verification_status="Open",
            eligibility_status="Eligible",
            matched_skills=["Python", "FastAPI"],
            missing_skills=["Kubernetes"],
            match_rationale="Strong Python and FastAPI fit.",
            apply_url="https://boards.greenhouse.io/cloudscale/jobs/42",
            source_url="https://boards.greenhouse.io/cloudscale/jobs/42",
            preferred_source="https://boards.greenhouse.io/cloudscale/jobs/42",
        )
    ]
    gap = {
        "possessed_skills": ["Python"],
        "skills_to_improve": ["FastAPI"],
        "high_priority_missing": ["Kubernetes"],
        "medium_priority_missing": [],
    }
    roadmap = {
        "items": [
            {
                "skill": "Kubernetes",
                "priority": "HIGH",
                "estimated_duration": "Estimate: 2-3 weeks",
                "why_it_matters": "Requested by CloudScale.",
                "suggested_project": "Deploy FastAPI service to local kind cluster.",
            }
        ]
    }
    return profile, listings, gap, roadmap


def test_email_validation_and_consent_enforcement():
    ok, _ = is_valid_recipient_email("student@university.edu")
    assert ok is True
    ok_bad, _ = is_valid_recipient_email("not-an-email")
    assert ok_bad is False

    profile, listings, gap, roadmap = _sample_data()
    svc = EmailService()
    res = svc.send_results_email(
        recipient_email="student@university.edu",
        consent_given=False,
        profile=profile,
        listings=listings,
        gap_report=gap,
        roadmap=roadmap,
    )
    assert res.ok is False
    assert "consent" in res.error_message.lower()


def test_email_template_uses_real_findings_and_no_emojis_or_em_dashes():
    profile, listings, gap, roadmap = _sample_data()
    subj, text, html_body = build_results_email_content(
        profile=profile, listings=listings, gap_report=gap, roadmap=roadmap
    )
    assert "CloudScale" in text and "CloudScale" in html_body
    assert "https://boards.greenhouse.io/cloudscale/jobs/42" in html_body
    assert "\u2014" not in subj and "\u2014" not in text and "\u2014" not in html_body
    assert "linear-gradient" not in html_body.lower()


def test_email_delivery_smtp_and_resend(tmp_path, monkeypatch):
    db = DatabaseManager(tmp_path / "email.db")
    profile, listings, gap, roadmap = _sample_data()

    # 1. Missing config fails cleanly
    monkeypatch.delenv("SMTP_HOST", raising=False)
    monkeypatch.delenv("SMTP_USER", raising=False)
    monkeypatch.delenv("SMTP_PASSWORD", raising=False)
    monkeypatch.delenv("EMAIL_API_KEY", raising=False)
    svc_missing = EmailService(db=db)
    res_missing = svc_missing.send_results_email(
        recipient_email="student@university.edu",
        consent_given=True,
        profile=profile,
        listings=listings,
    )
    assert res_missing.ok is False
    assert "not configured" in res_missing.error_message.lower()

    # 2. SMTP transport mocked
    monkeypatch.setenv("EMAIL_PROVIDER", "smtp")
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USER", "sender@example.com")
    monkeypatch.setenv("SMTP_PASSWORD", "supersecretpass")
    monkeypatch.setenv("EMAIL_FROM", "sender@example.com")

    mock_smtp = MagicMock()
    mock_smtp.__enter__.return_value = mock_smtp
    monkeypatch.setattr("smtplib.SMTP", lambda *a, **kw: mock_smtp)

    svc_smtp = EmailService(db=db)
    res_smtp = svc_smtp.send_results_email(
        recipient_email="student@university.edu",
        consent_given=True,
        profile=profile,
        listings=listings,
        gap_report=gap,
        roadmap=roadmap,
    )
    assert res_smtp.ok is True
    assert mock_smtp.send_message.called

    # 3. Duplicate-send prevention catches accidental repeat to same recipient
    res_dup = svc_smtp.send_results_email(
        recipient_email="student@university.edu",
        consent_given=True,
        profile=profile,
        listings=listings,
    )
    assert res_dup.ok is False
    assert "already sent" in res_dup.error_message.lower()

    # 4. Resend transport mocked (explicitly allowing resend or using another recipient)
    monkeypatch.setenv("EMAIL_PROVIDER", "resend")
    monkeypatch.setenv("EMAIL_API_KEY", "re_dummy_key")
    monkeypatch.setenv("EMAIL_FROM", "noreply@example.com")

    mock_post = MagicMock(return_value=MagicMock(ok=True, status_code=200))
    monkeypatch.setattr("requests.post", mock_post)

    svc_resend = EmailService(db=db)
    res_resend = svc_resend.send_results_email(
        recipient_email="student2@university.edu",
        consent_given=True,
        profile=profile,
        listings=listings,
    )
    assert res_resend.ok is True
    assert mock_post.called

    # 5. Failed HTTP response from provider fails safely without leaking keys
    mock_fail = MagicMock(return_value=MagicMock(ok=False, status_code=502, text="Bad Gateway"))
    monkeypatch.setattr("requests.post", mock_fail)
    res_fail = svc_resend.send_results_email(
        recipient_email="student3@university.edu",
        consent_given=True,
        profile=profile,
        listings=listings,
    )
    assert res_fail.ok is False
    assert "re_dummy_key" not in res_fail.error_message
