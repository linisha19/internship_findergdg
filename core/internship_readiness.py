"""Internship-specific technical readiness score calculator (separate from hiring probability and eligibility)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

from core.eligibility_checker import check_eligibility
from core.skill_extractor import canonicalize_skill, deduplicate_skills, extract_skills_from_text
from database.models import InternshipListing, ResumeAnalysisResult, StudentProfile


@dataclass
class InternshipReadinessReport:
    internship_id: str
    company: str
    role_title: str
    readiness_score: int  # 0-100 technical readiness (NOT hiring probability)
    required_skills_total: int
    required_skills_covered: List[str] = field(default_factory=list)
    missing_mandatory_skills: List[str] = field(default_factory=list)
    preferred_skills_total: int = 0
    preferred_skills_covered: List[str] = field(default_factory=list)
    partially_demonstrated_skills: List[str] = field(default_factory=list)
    listed_without_proof_skills: List[str] = field(default_factory=list)
    eligibility_status: str = "Eligibility unclear"
    eligibility_reasons: List[str] = field(default_factory=list)
    remaining_gaps: List[str] = field(default_factory=list)
    calculation_explanation: str = ""

    def to_dict(self) -> Dict[str, object]:
        return {
            "internship_id": self.internship_id,
            "company": self.company,
            "role_title": self.role_title,
            "readiness_score": self.readiness_score,
            "required_skills_total": self.required_skills_total,
            "required_skills_covered": self.required_skills_covered,
            "missing_mandatory_skills": self.missing_mandatory_skills,
            "preferred_skills_total": self.preferred_skills_total,
            "preferred_skills_covered": self.preferred_skills_covered,
            "partially_demonstrated_skills": self.partially_demonstrated_skills,
            "listed_without_proof_skills": self.listed_without_proof_skills,
            "eligibility_status": self.eligibility_status,
            "eligibility_reasons": self.eligibility_reasons,
            "remaining_gaps": self.remaining_gaps,
            "calculation_explanation": self.calculation_explanation,
        }


def calculate_internship_readiness(
    profile: StudentProfile,
    listing: InternshipListing,
    resume_analysis: Optional[ResumeAnalysisResult] = None,
) -> InternshipReadinessReport:
    """Compute technical readiness (0-100) for a single internship, keeping eligibility independent."""
    elig = check_eligibility(profile, listing)

    # Build skill evidence map from confirmed resume + profile
    evidence_map: Dict[str, str] = {}
    for sk in deduplicate_skills(profile.skills):
        evidence_map[sk.lower()] = "listed_without_evidence"

    if resume_analysis:
        for sk in deduplicate_skills(
            [
                *resume_analysis.technical_skills,
                *resume_analysis.programming_languages,
                *resume_analysis.frameworks,
                *resume_analysis.tools,
            ]
        ):
            evidence_map.setdefault(sk.lower(), "listed_without_evidence")
        for cs in resume_analysis.classified_skills:
            evidence_map[canonicalize_skill(cs.skill).lower()] = cs.evidence_status

    req_skills = deduplicate_skills(listing.skills_required)
    if not req_skills and listing.description_excerpt:
        req_skills = extract_skills_from_text(f"{listing.role_title} {listing.description_excerpt}")
    pref_skills = deduplicate_skills(listing.preferred_skills)

    req_covered: List[str] = []
    missing_mandatory: List[str] = []
    partial_skills: List[str] = []
    listed_only: List[str] = []

    req_points = 0.0
    for sk in req_skills:
        status = evidence_map.get(sk.lower(), "not_found")
        if status == "demonstrated":
            req_covered.append(sk)
            req_points += 1.0
        elif status == "partially_demonstrated":
            req_covered.append(sk)
            partial_skills.append(sk)
            req_points += 0.7
        elif status == "listed_without_evidence":
            req_covered.append(sk)
            listed_only.append(sk)
            req_points += 0.55
        else:
            missing_mandatory.append(sk)

    pref_covered: List[str] = []
    pref_missing: List[str] = []
    pref_points = 0.0
    for sk in pref_skills:
        status = evidence_map.get(sk.lower(), "not_found")
        if status == "demonstrated":
            pref_covered.append(sk)
            pref_points += 1.0
        elif status in ("partially_demonstrated", "listed_without_evidence"):
            pref_covered.append(sk)
            pref_points += 0.65
        else:
            pref_missing.append(sk)

    req_ratio = (req_points / len(req_skills)) if req_skills else 0.5
    pref_ratio = (pref_points / len(pref_skills)) if pref_skills else req_ratio

    # 80% weight on required skills evidence + 20% weight on preferred skills
    readiness = int(round((0.80 * req_ratio + 0.20 * pref_ratio) * 100)) if (req_skills or pref_skills) else 50
    readiness = max(0, min(100, readiness))

    remaining_gaps = [*missing_mandatory, *[s for s in pref_missing if s not in missing_mandatory]]
    explanation = (
        f"Calculated from {len(req_covered)}/{len(req_skills)} required skills "
        f"(80% weight, adjusted for project proof vs listed-only) and "
        f"{len(pref_covered)}/{len(pref_skills)} preferred skills (20% weight). "
        "This measures technical skill readiness only, not hiring probability or educational eligibility."
    )

    return InternshipReadinessReport(
        internship_id=listing.id,
        company=listing.company,
        role_title=listing.role_title,
        readiness_score=readiness,
        required_skills_total=len(req_skills),
        required_skills_covered=req_covered,
        missing_mandatory_skills=missing_mandatory,
        preferred_skills_total=len(pref_skills),
        preferred_skills_covered=pref_covered,
        partially_demonstrated_skills=partial_skills,
        listed_without_proof_skills=listed_only,
        eligibility_status=elig.status,
        eligibility_reasons=elig.reasons,
        remaining_gaps=remaining_gaps,
        calculation_explanation=explanation,
    )
