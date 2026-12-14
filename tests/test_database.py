"""Tests for SQLite persistence, saved internships, application tracker, and schema migrations."""

from core.profile_parser import normalize_profile
from database.db import DatabaseManager
from database.models import InternshipListing, SearchHistoryRecord


def test_sqlite_full_lifecycle(tmp_path):
    db = DatabaseManager(tmp_path / "test_app.db")

    # Profile CRUD
    prof = normalize_profile(
        {
            "profile_name": "Main",
            "degree": "B.Tech CS",
            "graduation_year": 2027,
            "skills": ["Python", "SQL"],
            "preferred_roles": ["Data Science Intern"],
        }
    )
    saved_prof = db.save_profile(prof)
    assert db.get_active_profile().id == saved_prof.id

    # Internship upsert
    job = InternshipListing(
        id="int_db_1",
        company="DataCorp",
        role_title="Data Science Intern",
        search_mode="hybrid",
        source_type="Official ATS",
        source_domain="boards.greenhouse.io",
        source_url="https://boards.greenhouse.io/datacorp/jobs/101",
        all_source_urls=["https://boards.greenhouse.io/datacorp/jobs/101"],
        retrieved_at="2026-12-14T10:00:00+00:00",
        last_verified_at="2026-12-14T10:00:00+00:00",
        match_score=88,
        verification_status="Open",
    )
    db.upsert_internships([job])
    assert db.get_internship("int_db_1").company == "DataCorp"

    # Save internship (idempotent, no duplicates) & update application status
    db.save_internship_for_profile(saved_prof.id, job.id, notes="Strong match")
    db.save_internship_for_profile(saved_prof.id, job.id, notes="Strong match")
    assert len(db.list_saved_internships(saved_prof.id)) == 1

    app = db.upsert_application(
        profile_id=saved_prof.id,
        internship_id=job.id,
        status="Applied",
        applied_date="2026-12-14",
        follow_up_date="2026-12-21",
        notes="Submitted via Greenhouse",
    )
    assert app.status == "Applied"
    apps = db.list_applications(saved_prof.id)
    assert len(apps) == 1
    assert apps[0]["applied_date"] == "2026-12-14"

    # Search history
    db.save_search_history(
        SearchHistoryRecord(
            id="",
            profile_id=saved_prof.id,
            search_mode="hybrid",
            queries_executed=["data science intern"],
            tasks_submitted=2,
            tasks_succeeded=2,
            opportunities_discovered=1,
            duration_seconds=3.4,
        )
    )
    assert len(db.list_search_history(saved_prof.id)) == 1

    # Delete application & saved entry
    db.delete_application(saved_prof.id, job.id)
    db.remove_saved_internship(saved_prof.id, job.id)
    assert db.list_applications(saved_prof.id) == []
    assert db.list_saved_internships(saved_prof.id) == []
