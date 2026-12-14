"""SQLite database repository with transactional persistence."""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from database.migrations import run_migrations
from database.models import (
    ApplicationRecord,
    ClassifiedSkill,
    InternshipListing,
    ResumeAnalysisResult,
    SavedInternshipRecord,
    SearchHistoryRecord,
    StudentProfile,
)
from utils.date_utils import utc_now_iso
from utils.logger import redact_secrets


class DatabaseManager:
    """Thread-safe SQLite database access layer for TinyFish Internship Finder."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        try:
            yield conn
        finally:
            conn.close()

    def initialize(self) -> None:
        with self.connection() as conn:
            run_migrations(conn)

    # ------------------------------------------------------------------
    # Student Profiles
    # ------------------------------------------------------------------
    def save_profile(self, profile: StudentProfile) -> StudentProfile:
        now = utc_now_iso()
        if not profile.id:
            profile.id = f"prof_{uuid.uuid4().hex[:12]}"
        if not profile.created_at:
            profile.created_at = now
        profile.updated_at = now

        with self.connection() as conn:
            with conn:
                if profile.is_active:
                    conn.execute("UPDATE student_profiles SET is_active = 0 WHERE id != ?", (profile.id,))
                conn.execute(
                    """
                    INSERT INTO student_profiles (
                        id, profile_name, full_name, email, degree, graduation_year,
                        skills_json, preferred_roles_json, preferred_domains_json,
                        preferred_locations_json, work_mode, preferred_companies_json,
                        search_mode, min_duration_months, min_stipend,
                        additional_experience, academic_projects_json, certifications_json,
                        is_active, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        profile_name=excluded.profile_name,
                        full_name=excluded.full_name,
                        email=excluded.email,
                        degree=excluded.degree,
                        graduation_year=excluded.graduation_year,
                        skills_json=excluded.skills_json,
                        preferred_roles_json=excluded.preferred_roles_json,
                        preferred_domains_json=excluded.preferred_domains_json,
                        preferred_locations_json=excluded.preferred_locations_json,
                        work_mode=excluded.work_mode,
                        preferred_companies_json=excluded.preferred_companies_json,
                        search_mode=excluded.search_mode,
                        min_duration_months=excluded.min_duration_months,
                        min_stipend=excluded.min_stipend,
                        additional_experience=excluded.additional_experience,
                        academic_projects_json=excluded.academic_projects_json,
                        certifications_json=excluded.certifications_json,
                        is_active=excluded.is_active,
                        updated_at=excluded.updated_at
                    """,
                    (
                        profile.id,
                        profile.profile_name,
                        profile.full_name,
                        profile.email,
                        profile.degree,
                        profile.graduation_year,
                        json.dumps(profile.skills),
                        json.dumps(profile.preferred_roles),
                        json.dumps(profile.preferred_domains),
                        json.dumps(profile.preferred_locations),
                        profile.work_mode,
                        json.dumps(profile.preferred_companies),
                        profile.search_mode,
                        profile.min_duration_months,
                        profile.min_stipend,
                        profile.additional_experience,
                        json.dumps(profile.academic_projects),
                        json.dumps(profile.certifications),
                        1 if profile.is_active else 0,
                        profile.created_at,
                        profile.updated_at,
                    ),
                )
        return profile

    @staticmethod
    def _row_to_profile(row: sqlite3.Row) -> StudentProfile:
        return StudentProfile(
            id=row["id"],
            profile_name=row["profile_name"],
            full_name=row["full_name"] or "",
            email=row["email"] or "",
            degree=row["degree"] or "",
            graduation_year=row["graduation_year"],
            skills=json.loads(row["skills_json"] or "[]"),
            preferred_roles=json.loads(row["preferred_roles_json"] or "[]"),
            preferred_domains=json.loads(row["preferred_domains_json"] or "[]"),
            preferred_locations=json.loads(row["preferred_locations_json"] or "[]"),
            work_mode=row["work_mode"] or "Any",
            preferred_companies=json.loads(row["preferred_companies_json"] or "[]"),
            search_mode=row["search_mode"] or "hybrid",
            min_duration_months=row["min_duration_months"],
            min_stipend=row["min_stipend"],
            additional_experience=row["additional_experience"] or "",
            academic_projects=json.loads(row["academic_projects_json"] or "[]"),
            certifications=json.loads(row["certifications_json"] or "[]"),
            is_active=bool(row["is_active"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def get_active_profile(self) -> Optional[StudentProfile]:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT * FROM student_profiles ORDER BY is_active DESC, updated_at DESC LIMIT 1"
            ).fetchone()
            return self._row_to_profile(row) if row else None

    def get_profile(self, profile_id: str) -> Optional[StudentProfile]:
        with self.connection() as conn:
            row = conn.execute("SELECT * FROM student_profiles WHERE id = ?", (profile_id,)).fetchone()
            return self._row_to_profile(row) if row else None

    def list_profiles(self) -> List[StudentProfile]:
        with self.connection() as conn:
            rows = conn.execute("SELECT * FROM student_profiles ORDER BY is_active DESC, updated_at DESC").fetchall()
            return [self._row_to_profile(r) for r in rows]

    def set_active_profile(self, profile_id: str) -> None:
        with self.connection() as conn:
            with conn:
                conn.execute("UPDATE student_profiles SET is_active = 0")
                conn.execute("UPDATE student_profiles SET is_active = 1 WHERE id = ?", (profile_id,))

    def delete_profile(self, profile_id: str) -> None:
        with self.connection() as conn:
            with conn:
                conn.execute("DELETE FROM student_profiles WHERE id = ?", (profile_id,))

    # ------------------------------------------------------------------
    # Resume & Extracted Skills
    # ------------------------------------------------------------------
    def save_resume_analysis(self, analysis: ResumeAnalysisResult) -> ResumeAnalysisResult:
        now = utc_now_iso()
        if not analysis.id:
            analysis.id = f"res_{uuid.uuid4().hex[:12]}"
        if not analysis.created_at:
            analysis.created_at = now
        analysis.updated_at = now

        with self.connection() as conn:
            with conn:
                # Invalidate older resume analyses for this profile when replacing.
                conn.execute("DELETE FROM extracted_skills WHERE profile_id = ?", (analysis.profile_id,))
                conn.execute("DELETE FROM resumes WHERE profile_id = ? AND id != ?", (analysis.profile_id, analysis.id))

                conn.execute(
                    """
                    INSERT INTO resumes (
                        id, profile_id, filename, file_hash, file_size_bytes,
                        extracted_text_preview, analysis_json, confirmed_by_user,
                        analysis_mode, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        filename=excluded.filename,
                        file_hash=excluded.file_hash,
                        file_size_bytes=excluded.file_size_bytes,
                        extracted_text_preview=excluded.extracted_text_preview,
                        analysis_json=excluded.analysis_json,
                        confirmed_by_user=excluded.confirmed_by_user,
                        analysis_mode=excluded.analysis_mode,
                        updated_at=excluded.updated_at
                    """,
                    (
                        analysis.id,
                        analysis.profile_id,
                        analysis.filename,
                        analysis.file_hash,
                        analysis.file_size_bytes,
                        analysis.extracted_text_preview[:2500],
                        analysis.model_dump_json(),
                        1 if analysis.confirmed_by_user else 0,
                        analysis.analysis_mode,
                        analysis.created_at,
                        analysis.updated_at,
                    ),
                )

                for cs in analysis.classified_skills:
                    conn.execute(
                        """
                        INSERT INTO extracted_skills (
                            id, resume_id, profile_id, skill, category,
                            evidence_status, supporting_evidence_json, confidence, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            f"sk_{uuid.uuid4().hex[:12]}",
                            analysis.id,
                            analysis.profile_id,
                            cs.skill,
                            cs.category,
                            cs.evidence_status,
                            json.dumps(cs.supporting_evidence),
                            float(cs.confidence),
                            now,
                        ),
                    )
        return analysis

    def get_latest_resume_analysis(self, profile_id: str) -> Optional[ResumeAnalysisResult]:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT * FROM resumes WHERE profile_id = ? ORDER BY updated_at DESC LIMIT 1",
                (profile_id,),
            ).fetchone()
            if not row:
                return None
            return ResumeAnalysisResult.model_validate_json(row["analysis_json"])

    def delete_resume_analysis(self, profile_id: str) -> None:
        with self.connection() as conn:
            with conn:
                conn.execute("DELETE FROM extracted_skills WHERE profile_id = ?", (profile_id,))
                conn.execute("DELETE FROM resumes WHERE profile_id = ?", (profile_id,))

    # ------------------------------------------------------------------
    # Internships & Sources
    # ------------------------------------------------------------------
    def upsert_internships(self, listings: List[InternshipListing]) -> None:
        if not listings:
            return
        with self.connection() as conn:
            with conn:
                for item in listings:
                    meta = {
                        "partially_matched_skills": item.partially_matched_skills,
                        "score_breakdown": item.score_breakdown,
                        "eligibility_reasons": item.eligibility_reasons,
                        "verification_notes": item.verification_notes,
                        "domain_tags": item.domain_tags,
                        "description_excerpt": item.description_excerpt,
                        "source_reliability": item.source_reliability,
                        "ats_job_id": item.ats_job_id,
                        "employment_type": item.employment_type,
                    }
                    conn.execute(
                        """
                        INSERT INTO internships (
                            id, company, role_title, search_mode, source_type, source_domain, source_url,
                            location, work_mode, duration, stipend, eligibility,
                            degree_requirements_json, graduation_year_requirements_json,
                            skills_required_json, preferred_skills_json, responsibilities_json,
                            posting_date, deadline, deadline_type, apply_url, preferred_source,
                            all_source_urls_json, retrieved_at, last_verified_at,
                            match_score, match_rationale, matched_skills_json, missing_skills_json,
                            eligibility_status, verification_status, confidence, metadata_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(id) DO UPDATE SET
                            company=excluded.company,
                            role_title=excluded.role_title,
                            search_mode=excluded.search_mode,
                            source_type=excluded.source_type,
                            source_domain=excluded.source_domain,
                            source_url=excluded.source_url,
                            location=excluded.location,
                            work_mode=excluded.work_mode,
                            duration=excluded.duration,
                            stipend=excluded.stipend,
                            eligibility=excluded.eligibility,
                            degree_requirements_json=excluded.degree_requirements_json,
                            graduation_year_requirements_json=excluded.graduation_year_requirements_json,
                            skills_required_json=excluded.skills_required_json,
                            preferred_skills_json=excluded.preferred_skills_json,
                            responsibilities_json=excluded.responsibilities_json,
                            posting_date=excluded.posting_date,
                            deadline=excluded.deadline,
                            deadline_type=excluded.deadline_type,
                            apply_url=excluded.apply_url,
                            preferred_source=excluded.preferred_source,
                            all_source_urls_json=excluded.all_source_urls_json,
                            retrieved_at=excluded.retrieved_at,
                            last_verified_at=excluded.last_verified_at,
                            match_score=excluded.match_score,
                            match_rationale=excluded.match_rationale,
                            matched_skills_json=excluded.matched_skills_json,
                            missing_skills_json=excluded.missing_skills_json,
                            eligibility_status=excluded.eligibility_status,
                            verification_status=excluded.verification_status,
                            confidence=excluded.confidence,
                            metadata_json=excluded.metadata_json
                        """,
                        (
                            item.id,
                            item.company,
                            item.role_title,
                            item.search_mode,
                            item.source_type,
                            item.source_domain,
                            item.source_url,
                            item.location,
                            item.work_mode,
                            item.duration,
                            item.stipend,
                            item.eligibility,
                            json.dumps(item.degree_requirements),
                            json.dumps(item.graduation_year_requirements),
                            json.dumps(item.skills_required),
                            json.dumps(item.preferred_skills),
                            json.dumps(item.responsibilities),
                            item.posting_date,
                            item.deadline,
                            item.deadline_type,
                            item.apply_url,
                            item.preferred_source,
                            json.dumps(item.all_source_urls),
                            item.retrieved_at,
                            item.last_verified_at,
                            int(item.match_score),
                            item.match_rationale,
                            json.dumps(item.matched_skills),
                            json.dumps(item.missing_skills),
                            item.eligibility_status,
                            item.verification_status,
                            float(item.confidence),
                            json.dumps(meta),
                        ),
                    )
                    conn.execute("DELETE FROM internship_sources WHERE internship_id = ?", (item.id,))
                    urls = item.all_source_urls or ([item.source_url] if item.source_url else [])
                    for u in urls:
                        is_off = 1 if (u == item.preferred_source or item.source_type in ("Company Career Page", "Official ATS")) else 0
                        conn.execute(
                            """
                            INSERT INTO internship_sources (
                                id, internship_id, source_url, source_domain, source_type, is_official, discovered_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                f"src_{uuid.uuid4().hex[:12]}",
                                item.id,
                                u,
                                item.source_domain,
                                item.source_type,
                                is_off,
                                item.retrieved_at or utc_now_iso(),
                            ),
                        )

    @staticmethod
    def _row_to_internship(row: sqlite3.Row) -> InternshipListing:
        meta = json.loads(row["metadata_json"] or "{}")
        return InternshipListing(
            id=row["id"],
            company=row["company"],
            role_title=row["role_title"],
            search_mode=row["search_mode"],
            source_type=row["source_type"],
            source_domain=row["source_domain"],
            source_url=row["source_url"],
            location=row["location"],
            work_mode=row["work_mode"],
            duration=row["duration"],
            stipend=row["stipend"],
            eligibility=row["eligibility"],
            degree_requirements=json.loads(row["degree_requirements_json"] or "[]"),
            graduation_year_requirements=json.loads(row["graduation_year_requirements_json"] or "[]"),
            skills_required=json.loads(row["skills_required_json"] or "[]"),
            preferred_skills=json.loads(row["preferred_skills_json"] or "[]"),
            responsibilities=json.loads(row["responsibilities_json"] or "[]"),
            posting_date=row["posting_date"],
            deadline=row["deadline"],
            deadline_type=row["deadline_type"],
            apply_url=row["apply_url"],
            preferred_source=row["preferred_source"],
            all_source_urls=json.loads(row["all_source_urls_json"] or "[]"),
            retrieved_at=row["retrieved_at"],
            last_verified_at=row["last_verified_at"],
            match_score=row["match_score"],
            match_rationale=row["match_rationale"],
            matched_skills=json.loads(row["matched_skills_json"] or "[]"),
            missing_skills=json.loads(row["missing_skills_json"] or "[]"),
            eligibility_status=row["eligibility_status"],
            verification_status=row["verification_status"],
            confidence=row["confidence"],
            partially_matched_skills=meta.get("partially_matched_skills", []),
            score_breakdown=meta.get("score_breakdown", {}),
            eligibility_reasons=meta.get("eligibility_reasons", []),
            verification_notes=meta.get("verification_notes", ""),
            domain_tags=meta.get("domain_tags", []),
            description_excerpt=meta.get("description_excerpt", ""),
            source_reliability=meta.get("source_reliability", "Medium"),
            ats_job_id=meta.get("ats_job_id", ""),
            employment_type=meta.get("employment_type", "Internship"),
        )

    def list_internships(self, limit: int = 200) -> List[InternshipListing]:
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM internships ORDER BY match_score DESC, retrieved_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [self._row_to_internship(r) for r in rows]

    def get_internship(self, internship_id: str) -> Optional[InternshipListing]:
        with self.connection() as conn:
            row = conn.execute("SELECT * FROM internships WHERE id = ?", (internship_id,)).fetchone()
            return self._row_to_internship(row) if row else None

    def clear_internships(self) -> None:
        with self.connection() as conn:
            with conn:
                conn.execute("DELETE FROM internships")

    # ------------------------------------------------------------------
    # Search History
    # ------------------------------------------------------------------
    def save_search_history(self, record: SearchHistoryRecord) -> SearchHistoryRecord:
        if not record.id:
            record.id = f"srch_{uuid.uuid4().hex[:12]}"
        if not record.created_at:
            record.created_at = utc_now_iso()
        with self.connection() as conn:
            with conn:
                conn.execute(
                    """
                    INSERT INTO search_history (
                        id, profile_id, search_mode, queries_executed_json, target_companies_json,
                        tasks_submitted, tasks_succeeded, tasks_failed, opportunities_discovered,
                        duration_seconds, status, error_summary, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record.id,
                        record.profile_id,
                        record.search_mode,
                        json.dumps(record.queries_executed),
                        json.dumps(record.target_companies),
                        record.tasks_submitted,
                        record.tasks_succeeded,
                        record.tasks_failed,
                        record.opportunities_discovered,
                        record.duration_seconds,
                        record.status,
                        redact_secrets(record.error_summary),
                        record.created_at,
                    ),
                )
        return record

    def list_search_history(self, profile_id: Optional[str] = None, limit: int = 20) -> List[SearchHistoryRecord]:
        with self.connection() as conn:
            if profile_id:
                rows = conn.execute(
                    "SELECT * FROM search_history WHERE profile_id = ? ORDER BY created_at DESC LIMIT ?",
                    (profile_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM search_history ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [
                SearchHistoryRecord(
                    id=r["id"],
                    profile_id=r["profile_id"],
                    search_mode=r["search_mode"],
                    queries_executed=json.loads(r["queries_executed_json"] or "[]"),
                    target_companies=json.loads(r["target_companies_json"] or "[]"),
                    tasks_submitted=r["tasks_submitted"],
                    tasks_succeeded=r["tasks_succeeded"],
                    tasks_failed=r["tasks_failed"],
                    opportunities_discovered=r["opportunities_discovered"],
                    duration_seconds=r["duration_seconds"],
                    status=r["status"],
                    error_summary=r["error_summary"] or "",
                    created_at=r["created_at"],
                )
                for r in rows
            ]

    # ------------------------------------------------------------------
    # Saved Internships & Application Tracker
    # ------------------------------------------------------------------
    def save_internship_for_profile(self, profile_id: str, internship_id: str, notes: str = "") -> SavedInternshipRecord:
        now = utc_now_iso()
        rec_id = f"sav_{uuid.uuid4().hex[:12]}"
        with self.connection() as conn:
            with conn:
                conn.execute(
                    """
                    INSERT INTO saved_internships (id, profile_id, internship_id, saved_at, notes)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(profile_id, internship_id) DO UPDATE SET
                        notes=CASE WHEN excluded.notes != '' THEN excluded.notes ELSE saved_internships.notes END
                    """,
                    (rec_id, profile_id, internship_id, now, notes),
                )
                row = conn.execute(
                    "SELECT * FROM saved_internships WHERE profile_id = ? AND internship_id = ?",
                    (profile_id, internship_id),
                ).fetchone()
                # Also ensure an application tracking row exists cleanly at "Interested".
                conn.execute(
                    """
                    INSERT OR IGNORE INTO applications (
                        id, profile_id, internship_id, status, applied_date, follow_up_date, notes, updated_at
                    ) VALUES (?, ?, ?, 'Interested', '', '', ?, ?)
                    """,
                    (f"app_{uuid.uuid4().hex[:12]}", profile_id, internship_id, notes, now),
                )
        return SavedInternshipRecord(
            id=row["id"],
            profile_id=row["profile_id"],
            internship_id=row["internship_id"],
            saved_at=row["saved_at"],
            notes=row["notes"] or "",
        )

    def remove_saved_internship(self, profile_id: str, internship_id: str) -> None:
        with self.connection() as conn:
            with conn:
                conn.execute(
                    "DELETE FROM saved_internships WHERE profile_id = ? AND internship_id = ?",
                    (profile_id, internship_id),
                )

    def list_saved_internships(self, profile_id: str) -> List[Dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute(
                """
                SELECT s.id AS saved_id, s.saved_at, s.notes AS saved_notes, i.*
                FROM saved_internships s
                JOIN internships i ON i.id = s.internship_id
                WHERE s.profile_id = ?
                ORDER BY s.saved_at DESC
                """,
                (profile_id,),
            ).fetchall()
            results: List[Dict[str, Any]] = []
            for r in rows:
                results.append(
                    {
                        "saved_id": r["saved_id"],
                        "saved_at": r["saved_at"],
                        "saved_notes": r["saved_notes"] or "",
                        "internship": self._row_to_internship(r),
                    }
                )
            return results

    def upsert_application(
        self,
        profile_id: str,
        internship_id: str,
        status: str,
        applied_date: str = "",
        follow_up_date: str = "",
        notes: str = "",
    ) -> ApplicationRecord:
        now = utc_now_iso()
        app_id = f"app_{uuid.uuid4().hex[:12]}"
        with self.connection() as conn:
            with conn:
                conn.execute(
                    """
                    INSERT INTO applications (
                        id, profile_id, internship_id, status, applied_date, follow_up_date, notes, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(profile_id, internship_id) DO UPDATE SET
                        status=excluded.status,
                        applied_date=excluded.applied_date,
                        follow_up_date=excluded.follow_up_date,
                        notes=excluded.notes,
                        updated_at=excluded.updated_at
                    """,
                    (app_id, profile_id, internship_id, status, applied_date, follow_up_date, notes, now),
                )
                row = conn.execute(
                    "SELECT * FROM applications WHERE profile_id = ? AND internship_id = ?",
                    (profile_id, internship_id),
                ).fetchone()
        return ApplicationRecord(
            id=row["id"],
            profile_id=row["profile_id"],
            internship_id=row["internship_id"],
            status=row["status"],
            applied_date=row["applied_date"] or "",
            follow_up_date=row["follow_up_date"] or "",
            notes=row["notes"] or "",
            updated_at=row["updated_at"],
        )

    def delete_application(self, profile_id: str, internship_id: str) -> None:
        with self.connection() as conn:
            with conn:
                conn.execute(
                    "DELETE FROM applications WHERE profile_id = ? AND internship_id = ?",
                    (profile_id, internship_id),
                )

    def list_applications(self, profile_id: str) -> List[Dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute(
                """
                SELECT a.id AS app_id, a.status AS app_status, a.applied_date, a.follow_up_date,
                       a.notes AS app_notes, a.updated_at AS app_updated_at, i.*
                FROM applications a
                JOIN internships i ON i.id = a.internship_id
                WHERE a.profile_id = ?
                ORDER BY a.updated_at DESC
                """,
                (profile_id,),
            ).fetchall()
            out: List[Dict[str, Any]] = []
            for r in rows:
                out.append(
                    {
                        "app_id": r["app_id"],
                        "status": r["app_status"],
                        "applied_date": r["applied_date"] or "",
                        "follow_up_date": r["follow_up_date"] or "",
                        "notes": r["app_notes"] or "",
                        "updated_at": r["app_updated_at"],
                        "internship": self._row_to_internship(r),
                    }
                )
            return out

    # ------------------------------------------------------------------
    # Gap Analyses & Learning Roadmaps
    # ------------------------------------------------------------------
    def save_gap_analysis(self, profile_id: str, fingerprint: str, report: Dict[str, Any]) -> None:
        now = utc_now_iso()
        with self.connection() as conn:
            with conn:
                conn.execute("DELETE FROM skill_gap_analyses WHERE profile_id = ?", (profile_id,))
                conn.execute(
                    """
                    INSERT INTO skill_gap_analyses (id, profile_id, fingerprint, report_json, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (f"gap_{uuid.uuid4().hex[:12]}", profile_id, fingerprint, json.dumps(report), now),
                )

    def get_gap_analysis(self, profile_id: str, fingerprint: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with self.connection() as conn:
            if fingerprint:
                row = conn.execute(
                    "SELECT report_json FROM skill_gap_analyses WHERE profile_id = ? AND fingerprint = ? ORDER BY created_at DESC LIMIT 1",
                    (profile_id, fingerprint),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT report_json FROM skill_gap_analyses WHERE profile_id = ? ORDER BY created_at DESC LIMIT 1",
                    (profile_id,),
                ).fetchone()
            return json.loads(row["report_json"]) if row else None

    def save_learning_roadmap(self, profile_id: str, fingerprint: str, roadmap: Dict[str, Any]) -> None:
        now = utc_now_iso()
        with self.connection() as conn:
            with conn:
                conn.execute("DELETE FROM learning_roadmaps WHERE profile_id = ?", (profile_id,))
                conn.execute(
                    """
                    INSERT INTO learning_roadmaps (id, profile_id, fingerprint, roadmap_json, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (f"rdm_{uuid.uuid4().hex[:12]}", profile_id, fingerprint, json.dumps(roadmap), now),
                )

    def get_learning_roadmap(self, profile_id: str, fingerprint: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with self.connection() as conn:
            if fingerprint:
                row = conn.execute(
                    "SELECT roadmap_json FROM learning_roadmaps WHERE profile_id = ? AND fingerprint = ? ORDER BY created_at DESC LIMIT 1",
                    (profile_id, fingerprint),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT roadmap_json FROM learning_roadmaps WHERE profile_id = ? ORDER BY created_at DESC LIMIT 1",
                    (profile_id,),
                ).fetchone()
            return json.loads(row["roadmap_json"]) if row else None

    # ------------------------------------------------------------------
    # API Execution Logs
    # ------------------------------------------------------------------
    def log_api_execution(
        self,
        *,
        service: str,
        operation: str,
        status: str,
        duration_ms: int = 0,
        http_status: Optional[int] = None,
        error_message: str = "",
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        with self.connection() as conn:
            with conn:
                conn.execute(
                    """
                    INSERT INTO api_execution_logs (
                        id, service, operation, status, duration_ms, http_status, error_message, details_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        f"api_{uuid.uuid4().hex[:12]}",
                        service,
                        operation,
                        status,
                        int(duration_ms),
                        http_status,
                        redact_secrets(error_message)[:1000],
                        json.dumps(details or {}, default=str),
                        utc_now_iso(),
                    ),
                )

    def list_api_logs(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM api_execution_logs ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_api_stats(self) -> Dict[str, Any]:
        with self.connection() as conn:
            rows = conn.execute(
                """
                SELECT service, status, COUNT(*) AS cnt, AVG(duration_ms) AS avg_ms
                FROM api_execution_logs
                GROUP BY service, status
                """
            ).fetchall()
            stats: Dict[str, Any] = {"by_service": {}}
            for r in rows:
                svc = r["service"]
                entry = stats["by_service"].setdefault(svc, {"success": 0, "failed": 0, "avg_duration_ms": 0.0})
                if r["status"] == "success":
                    entry["success"] += r["cnt"]
                else:
                    entry["failed"] += r["cnt"]
                entry["avg_duration_ms"] = round(float(r["avg_ms"] or 0.0), 1)
            return stats
