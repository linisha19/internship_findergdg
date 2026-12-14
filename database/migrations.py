"""SQLite schema initialization and versioned migrations."""

from __future__ import annotations

import sqlite3
from typing import Callable, List, Tuple

from utils.date_utils import utc_now_iso


def _migration_001_initial_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS student_profiles (
            id TEXT PRIMARY KEY,
            profile_name TEXT NOT NULL,
            full_name TEXT DEFAULT '',
            email TEXT DEFAULT '',
            degree TEXT NOT NULL,
            graduation_year INTEGER,
            skills_json TEXT NOT NULL,
            preferred_roles_json TEXT NOT NULL,
            preferred_domains_json TEXT DEFAULT '[]',
            preferred_locations_json TEXT DEFAULT '[]',
            work_mode TEXT DEFAULT 'Any',
            preferred_companies_json TEXT DEFAULT '[]',
            search_mode TEXT DEFAULT 'hybrid',
            min_duration_months INTEGER,
            min_stipend REAL,
            additional_experience TEXT DEFAULT '',
            academic_projects_json TEXT DEFAULT '[]',
            certifications_json TEXT DEFAULT '[]',
            is_active INTEGER DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS resumes (
            id TEXT PRIMARY KEY,
            profile_id TEXT NOT NULL,
            filename TEXT NOT NULL,
            file_hash TEXT NOT NULL,
            file_size_bytes INTEGER DEFAULT 0,
            extracted_text_preview TEXT DEFAULT '',
            analysis_json TEXT NOT NULL,
            confirmed_by_user INTEGER DEFAULT 0,
            analysis_mode TEXT DEFAULT 'deterministic',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (profile_id) REFERENCES student_profiles(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS extracted_skills (
            id TEXT PRIMARY KEY,
            resume_id TEXT NOT NULL,
            profile_id TEXT NOT NULL,
            skill TEXT NOT NULL,
            category TEXT NOT NULL,
            evidence_status TEXT NOT NULL,
            supporting_evidence_json TEXT DEFAULT '[]',
            confidence REAL DEFAULT 0.7,
            created_at TEXT NOT NULL,
            FOREIGN KEY (resume_id) REFERENCES resumes(id) ON DELETE CASCADE,
            FOREIGN KEY (profile_id) REFERENCES student_profiles(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS internships (
            id TEXT PRIMARY KEY,
            company TEXT NOT NULL,
            role_title TEXT NOT NULL,
            search_mode TEXT NOT NULL,
            source_type TEXT NOT NULL,
            source_domain TEXT NOT NULL,
            source_url TEXT NOT NULL,
            location TEXT DEFAULT 'Not stated',
            work_mode TEXT DEFAULT 'Not stated',
            duration TEXT DEFAULT 'Not stated',
            stipend TEXT DEFAULT 'Not stated',
            eligibility TEXT DEFAULT 'Not stated',
            degree_requirements_json TEXT DEFAULT '[]',
            graduation_year_requirements_json TEXT DEFAULT '[]',
            skills_required_json TEXT DEFAULT '[]',
            preferred_skills_json TEXT DEFAULT '[]',
            responsibilities_json TEXT DEFAULT '[]',
            posting_date TEXT DEFAULT 'Not stated',
            deadline TEXT DEFAULT 'Not stated',
            deadline_type TEXT DEFAULT 'Not stated',
            apply_url TEXT DEFAULT '',
            preferred_source TEXT DEFAULT '',
            all_source_urls_json TEXT DEFAULT '[]',
            retrieved_at TEXT NOT NULL,
            last_verified_at TEXT NOT NULL,
            match_score INTEGER DEFAULT 0,
            match_rationale TEXT DEFAULT '',
            matched_skills_json TEXT DEFAULT '[]',
            missing_skills_json TEXT DEFAULT '[]',
            eligibility_status TEXT DEFAULT 'Eligibility unclear',
            verification_status TEXT DEFAULT 'Unverified',
            confidence REAL DEFAULT 0.0,
            metadata_json TEXT DEFAULT '{}'
        );

        CREATE TABLE IF NOT EXISTS internship_sources (
            id TEXT PRIMARY KEY,
            internship_id TEXT NOT NULL,
            source_url TEXT NOT NULL,
            source_domain TEXT NOT NULL,
            source_type TEXT NOT NULL,
            is_official INTEGER DEFAULT 0,
            discovered_at TEXT NOT NULL,
            FOREIGN KEY (internship_id) REFERENCES internships(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS search_history (
            id TEXT PRIMARY KEY,
            profile_id TEXT NOT NULL,
            search_mode TEXT NOT NULL,
            queries_executed_json TEXT DEFAULT '[]',
            target_companies_json TEXT DEFAULT '[]',
            tasks_submitted INTEGER DEFAULT 0,
            tasks_succeeded INTEGER DEFAULT 0,
            tasks_failed INTEGER DEFAULT 0,
            opportunities_discovered INTEGER DEFAULT 0,
            duration_seconds REAL DEFAULT 0.0,
            status TEXT DEFAULT 'COMPLETED',
            error_summary TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY (profile_id) REFERENCES student_profiles(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS saved_internships (
            id TEXT PRIMARY KEY,
            profile_id TEXT NOT NULL,
            internship_id TEXT NOT NULL,
            saved_at TEXT NOT NULL,
            notes TEXT DEFAULT '',
            UNIQUE(profile_id, internship_id),
            FOREIGN KEY (profile_id) REFERENCES student_profiles(id) ON DELETE CASCADE,
            FOREIGN KEY (internship_id) REFERENCES internships(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS applications (
            id TEXT PRIMARY KEY,
            profile_id TEXT NOT NULL,
            internship_id TEXT NOT NULL,
            status TEXT NOT NULL,
            applied_date TEXT DEFAULT '',
            follow_up_date TEXT DEFAULT '',
            notes TEXT DEFAULT '',
            updated_at TEXT NOT NULL,
            UNIQUE(profile_id, internship_id),
            FOREIGN KEY (profile_id) REFERENCES student_profiles(id) ON DELETE CASCADE,
            FOREIGN KEY (internship_id) REFERENCES internships(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS skill_gap_analyses (
            id TEXT PRIMARY KEY,
            profile_id TEXT NOT NULL,
            fingerprint TEXT NOT NULL,
            report_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (profile_id) REFERENCES student_profiles(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS learning_roadmaps (
            id TEXT PRIMARY KEY,
            profile_id TEXT NOT NULL,
            fingerprint TEXT NOT NULL,
            roadmap_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (profile_id) REFERENCES student_profiles(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS api_execution_logs (
            id TEXT PRIMARY KEY,
            service TEXT NOT NULL,
            operation TEXT NOT NULL,
            status TEXT NOT NULL,
            duration_ms INTEGER DEFAULT 0,
            http_status INTEGER,
            error_message TEXT DEFAULT '',
            details_json TEXT DEFAULT '{}',
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_internships_match ON internships(match_score DESC);
        CREATE INDEX IF NOT EXISTS idx_internships_company ON internships(company);
        CREATE INDEX IF NOT EXISTS idx_saved_profile ON saved_internships(profile_id);
        CREATE INDEX IF NOT EXISTS idx_apps_profile ON applications(profile_id);
        CREATE INDEX IF NOT EXISTS idx_api_logs_service ON api_execution_logs(service, created_at DESC);
        """
    )


MIGRATIONS: List[Tuple[int, str, Callable[[sqlite3.Connection], None]]] = [
    (1, "initial_schema", _migration_001_initial_schema),
]


def run_migrations(conn: sqlite3.Connection) -> None:
    """Apply any pending SQLite schema migrations atomically."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TEXT NOT NULL
        )
        """
    )
    rows = conn.execute("SELECT version FROM schema_migrations").fetchall()
    applied = {int(r[0]) for r in rows}

    for version, name, fn in MIGRATIONS:
        if version in applied:
            continue
        with conn:
            fn(conn)
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                (version, name, utc_now_iso()),
            )
