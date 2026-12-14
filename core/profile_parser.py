"""Student profile parsing, normalization, fingerprinting, and comparison."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Tuple

from config import SUPPORTED_DOMAINS
from database.models import StudentProfile
from utils.validators import clean_string_list, validate_student_profile_dict


def normalize_profile(raw: Dict[str, Any], *, existing_id: str = "") -> StudentProfile:
    """Build a clean, deduplicated StudentProfile from form or imported data."""
    grad_year = raw.get("graduation_year")
    try:
        grad_year_int = int(grad_year) if grad_year not in (None, "", 0) else None
    except (TypeError, ValueError):
        grad_year_int = None

    min_dur = raw.get("min_duration_months")
    try:
        min_dur_int = int(min_dur) if min_dur not in (None, "", 0) else None
    except (TypeError, ValueError):
        min_dur_int = None

    min_stipend = raw.get("min_stipend")
    try:
        min_stipend_f = float(min_stipend) if min_stipend not in (None, "", 0) else None
    except (TypeError, ValueError):
        min_stipend_f = None

    domains = clean_string_list(raw.get("preferred_domains"))
    # Keep recognized domain casing where applicable.
    domain_lookup = {d.lower(): d for d in SUPPORTED_DOMAINS}
    normalized_domains = [domain_lookup.get(d.lower(), d) for d in domains]

    mode = str(raw.get("search_mode") or "hybrid").strip().lower()
    if mode not in {"discover", "target", "hybrid"}:
        mode = "hybrid"

    work_mode = str(raw.get("work_mode") or "Any").strip().title()
    if work_mode not in {"Any", "Remote", "Hybrid", "Onsite"}:
        work_mode = "Any"

    return StudentProfile(
        id=existing_id or str(raw.get("id") or ""),
        profile_name=str(raw.get("profile_name") or "Primary Profile").strip() or "Primary Profile",
        full_name=str(raw.get("full_name") or "").strip(),
        email=str(raw.get("email") or "").strip(),
        degree=str(raw.get("degree") or "").strip(),
        graduation_year=grad_year_int,
        skills=clean_string_list(raw.get("skills")),
        preferred_roles=clean_string_list(raw.get("preferred_roles")),
        preferred_domains=normalized_domains,
        preferred_locations=clean_string_list(raw.get("preferred_locations")),
        work_mode=work_mode,
        preferred_companies=clean_string_list(raw.get("preferred_companies")),
        search_mode=mode,
        min_duration_months=min_dur_int,
        min_stipend=min_stipend_f,
        additional_experience=str(raw.get("additional_experience") or "").strip(),
        academic_projects=clean_string_list(raw.get("academic_projects")),
        certifications=clean_string_list(raw.get("certifications")),
        is_active=bool(raw.get("is_active", True)),
        created_at=str(raw.get("created_at") or ""),
        updated_at=str(raw.get("updated_at") or ""),
    )


def validate_profile(profile: StudentProfile) -> Tuple[bool, List[str]]:
    """Validate a StudentProfile model."""
    return validate_student_profile_dict(profile.model_dump())


def compute_profile_fingerprint(profile: StudentProfile) -> str:
    """Stable hash of profile attributes affecting matching and skill gap analysis."""
    payload = {
        "degree": profile.degree.lower(),
        "graduation_year": profile.graduation_year,
        "skills": sorted(s.lower() for s in profile.skills),
        "preferred_roles": sorted(r.lower() for r in profile.preferred_roles),
        "preferred_domains": sorted(d.lower() for d in profile.preferred_domains),
        "preferred_locations": sorted(l.lower() for l in profile.preferred_locations),
        "work_mode": profile.work_mode.lower(),
        "preferred_companies": sorted(c.lower() for c in profile.preferred_companies),
        "min_duration_months": profile.min_duration_months,
        "min_stipend": profile.min_stipend,
        "academic_projects": sorted(p.lower() for p in profile.academic_projects),
        "additional_experience": profile.additional_experience.lower()[:500],
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def summarize_profile_for_llm(profile: StudentProfile) -> str:
    """Compact factual text summary of the student profile."""
    parts = [
        f"Degree: {profile.degree or 'Not stated'}",
        f"Graduation Year: {profile.graduation_year or 'Not stated'}",
        f"Skills: {', '.join(profile.skills) or 'None listed'}",
        f"Preferred Roles: {', '.join(profile.preferred_roles) or 'None listed'}",
        f"Preferred Domains: {', '.join(profile.preferred_domains) or 'Any'}",
        f"Preferred Locations: {', '.join(profile.preferred_locations) or 'Any'}",
        f"Work Mode: {profile.work_mode}",
    ]
    if profile.academic_projects:
        parts.append(f"Projects: {'; '.join(profile.academic_projects[:6])}")
    if profile.certifications:
        parts.append(f"Certifications: {', '.join(profile.certifications[:6])}")
    if profile.additional_experience:
        parts.append(f"Experience: {profile.additional_experience[:600]}")
    return "\n".join(parts)


def compare_profiles(p1: StudentProfile, p2: StudentProfile) -> Dict[str, Any]:
    """Compare two saved profiles for side-by-side inspection."""
    s1 = {s.lower(): s for s in p1.skills}
    s2 = {s.lower(): s for s in p2.skills}
    shared_keys = set(s1) & set(s2)
    only_1 = [s1[k] for k in sorted(set(s1) - set(s2))]
    only_2 = [s2[k] for k in sorted(set(s2) - set(s1))]
    shared = [s1[k] for k in sorted(shared_keys)]
    return {
        "profile_a": p1.profile_name,
        "profile_b": p2.profile_name,
        "shared_skills": shared,
        "unique_to_a": only_1,
        "unique_to_b": only_2,
        "degree_a": p1.degree,
        "degree_b": p2.degree,
        "graduation_year_a": p1.graduation_year,
        "graduation_year_b": p2.graduation_year,
        "domains_a": p1.preferred_domains,
        "domains_b": p2.preferred_domains,
        "roles_a": p1.preferred_roles,
        "roles_b": p2.preferred_roles,
    }
