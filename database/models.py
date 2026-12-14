"""Pydantic data models for profiles, resumes, internships, gap analysis, and tracking."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class StudentProfile(BaseModel):
    id: str
    profile_name: str = "Primary Profile"
    full_name: str = ""
    email: str = ""
    degree: str = ""
    graduation_year: Optional[int] = None
    skills: List[str] = Field(default_factory=list)
    preferred_roles: List[str] = Field(default_factory=list)
    preferred_domains: List[str] = Field(default_factory=list)
    preferred_locations: List[str] = Field(default_factory=list)
    work_mode: str = "Any"  # Any | Remote | Hybrid | Onsite
    preferred_companies: List[str] = Field(default_factory=list)
    search_mode: str = "hybrid"  # discover | target | hybrid
    min_duration_months: Optional[int] = None
    min_stipend: Optional[float] = None
    additional_experience: str = ""
    academic_projects: List[str] = Field(default_factory=list)
    certifications: List[str] = Field(default_factory=list)
    is_active: bool = True
    created_at: str = ""
    updated_at: str = ""


class ClassifiedSkill(BaseModel):
    skill: str
    category: str = "Technical Skill"  # Programming Language | Framework | Tool | Domain | Technical Skill
    evidence_status: str = "listed_without_evidence"
    # demonstrated | partially_demonstrated | listed_without_evidence | not_found
    supporting_evidence: List[str] = Field(default_factory=list)
    confidence: float = 0.7


class ResumeAnalysisResult(BaseModel):
    id: str
    profile_id: str
    filename: str
    file_hash: str
    file_size_bytes: int = 0
    extracted_text_preview: str = ""
    education: List[str] = Field(default_factory=list)
    graduation_year: Optional[int] = None
    technical_skills: List[str] = Field(default_factory=list)
    programming_languages: List[str] = Field(default_factory=list)
    frameworks: List[str] = Field(default_factory=list)
    tools: List[str] = Field(default_factory=list)
    certifications: List[str] = Field(default_factory=list)
    projects: List[Dict[str, Any]] = Field(default_factory=list)
    work_experience: List[Dict[str, Any]] = Field(default_factory=list)
    internship_experience: List[Dict[str, Any]] = Field(default_factory=list)
    achievements: List[str] = Field(default_factory=list)
    classified_skills: List[ClassifiedSkill] = Field(default_factory=list)
    confirmed_by_user: bool = False
    analysis_mode: str = "deterministic"  # llm | deterministic
    created_at: str = ""
    updated_at: str = ""


class InternshipListing(BaseModel):
    """Canonical schema specified for every discovered internship."""

    id: str = ""
    company: str = "Not stated"
    role_title: str = "Not stated"
    search_mode: str = "hybrid"
    source_type: str = "Job Board"
    source_domain: str = "Not stated"
    source_url: str = ""
    location: str = "Not stated"
    work_mode: str = "Not stated"
    duration: str = "Not stated"
    stipend: str = "Not stated"
    eligibility: str = "Not stated"
    degree_requirements: List[str] = Field(default_factory=list)
    graduation_year_requirements: List[str] = Field(default_factory=list)
    skills_required: List[str] = Field(default_factory=list)
    preferred_skills: List[str] = Field(default_factory=list)
    responsibilities: List[str] = Field(default_factory=list)
    posting_date: str = "Not stated"
    deadline: str = "Not stated"
    deadline_type: str = "Not stated"
    apply_url: str = ""
    preferred_source: str = ""
    all_source_urls: List[str] = Field(default_factory=list)
    retrieved_at: str = ""
    last_verified_at: str = ""
    match_score: int = 0
    match_rationale: str = ""
    matched_skills: List[str] = Field(default_factory=list)
    missing_skills: List[str] = Field(default_factory=list)
    eligibility_status: str = "Eligibility unclear"
    verification_status: str = "Unverified"  # Open | Closed | Unverified
    confidence: float = 0.0

    # Rich internal/UI metadata (preserved alongside canonical fields)
    partially_matched_skills: List[str] = Field(default_factory=list)
    score_breakdown: Dict[str, Any] = Field(default_factory=dict)
    eligibility_reasons: List[str] = Field(default_factory=list)
    verification_notes: str = ""
    domain_tags: List[str] = Field(default_factory=list)
    description_excerpt: str = ""
    source_reliability: str = "Medium"  # High | Medium | Standard
    ats_job_id: str = ""
    employment_type: str = "Internship"

    def to_canonical_dict(self) -> Dict[str, Any]:
        """Return exact 31-field canonical internship schema."""
        return {
            "id": self.id,
            "company": self.company,
            "role_title": self.role_title,
            "search_mode": self.search_mode,
            "source_type": self.source_type,
            "source_domain": self.source_domain,
            "source_url": self.source_url,
            "location": self.location,
            "work_mode": self.work_mode,
            "duration": self.duration,
            "stipend": self.stipend,
            "eligibility": self.eligibility,
            "degree_requirements": list(self.degree_requirements),
            "graduation_year_requirements": list(self.graduation_year_requirements),
            "skills_required": list(self.skills_required),
            "preferred_skills": list(self.preferred_skills),
            "responsibilities": list(self.responsibilities),
            "posting_date": self.posting_date,
            "deadline": self.deadline,
            "deadline_type": self.deadline_type,
            "apply_url": self.apply_url,
            "preferred_source": self.preferred_source,
            "all_source_urls": list(self.all_source_urls),
            "retrieved_at": self.retrieved_at,
            "last_verified_at": self.last_verified_at,
            "match_score": int(self.match_score),
            "match_rationale": self.match_rationale,
            "matched_skills": list(self.matched_skills),
            "missing_skills": list(self.missing_skills),
            "eligibility_status": self.eligibility_status,
            "verification_status": self.verification_status,
            "confidence": round(float(self.confidence), 3),
        }


class SearchHistoryRecord(BaseModel):
    id: str
    profile_id: str
    search_mode: str
    queries_executed: List[str] = Field(default_factory=list)
    target_companies: List[str] = Field(default_factory=list)
    tasks_submitted: int = 0
    tasks_succeeded: int = 0
    tasks_failed: int = 0
    opportunities_discovered: int = 0
    duration_seconds: float = 0.0
    status: str = "COMPLETED"
    error_summary: str = ""
    created_at: str = ""


class SavedInternshipRecord(BaseModel):
    id: str
    profile_id: str
    internship_id: str
    saved_at: str = ""
    notes: str = ""


class ApplicationRecord(BaseModel):
    id: str
    profile_id: str
    internship_id: str
    status: str = "Interested"
    applied_date: str = ""
    follow_up_date: str = ""
    notes: str = ""
    updated_at: str = ""
