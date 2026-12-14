"""Independent educational, graduation-year, and location/visa eligibility checker."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List

from database.models import InternshipListing, StudentProfile


@dataclass
class EligibilityResult:
    status: str  # Eligible | Potentially eligible | Not eligible | Eligibility unclear
    reasons: List[str] = field(default_factory=list)
    education_fit_ratio: float = 0.6  # 0.0 to 1.0 (neutral 0.6 when unclear)


def _classify_student_degree_level(degree: str) -> str:
    low = (degree or "").lower()
    if any(k in low for k in ("phd", "ph.d", "doctor", "doctoral")):
        return "phd"
    if any(k in low for k in ("master", "m.tech", "mtech", "m.sc", "msc", "ms ", "m.s", "mba", "postgrad")):
        return "masters"
    if any(k in low for k in ("bachelor", "b.tech", "btech", "b.e", "b.sc", "bsc", "bs ", "b.s", "undergrad")):
        return "bachelors"
    if any(k in low for k in ("diploma", "associate")):
        return "diploma"
    return "unknown"


def _allowed_degree_levels(reqs: List[str], eligibility_text: str) -> set[str]:
    combined = f"{' '.join(reqs)} {eligibility_text}".lower()
    levels: set[str] = set()
    if any(k in combined for k in ("bachelor", "b.tech", "b.e", "undergraduate", "bs ", "b.sc", "ug ")):
        levels.add("bachelors")
    if any(k in combined for k in ("master", "m.tech", "m.sc", "ms ", "mba", "graduate student", "postgraduate")):
        levels.add("masters")
    if any(k in combined for k in ("phd", "ph.d", "doctoral", "doctorate")):
        levels.add("phd")
    return levels


def check_eligibility(profile: StudentProfile, listing: InternshipListing) -> EligibilityResult:
    """Evaluate student eligibility independently of technical skill match."""
    reasons: List[str] = []
    confirmed_checks = 0
    failed_checks = 0
    unclear_checks = 0

    elig_text = "" if listing.eligibility == "Not stated" else listing.eligibility
    # 1. Graduation year check
    req_years = [str(y).strip() for y in listing.graduation_year_requirements if re.fullmatch(r"20\d{2}", str(y).strip())]
    if req_years:
        if profile.graduation_year is None:
            unclear_checks += 1
            reasons.append(f"Listing specifies graduation year(s) {', '.join(req_years)}, but student graduation year is missing.")
        elif str(profile.graduation_year) in req_years:
            confirmed_checks += 1
            reasons.append(f"Meets stated graduation year requirement ({profile.graduation_year}).")
        else:
            failed_checks += 1
            reasons.append(
                f"Graduation year mismatch: student is {profile.graduation_year}, listing requires {', '.join(req_years)}."
            )
    else:
        unclear_checks += 1

    # 2. Degree level check
    allowed_levels = _allowed_degree_levels(listing.degree_requirements, elig_text)
    student_level = _classify_student_degree_level(profile.degree)
    if allowed_levels:
        if student_level == "unknown":
            unclear_checks += 1
            reasons.append("Degree requirement stated, but student degree level could not be mapped unambiguously.")
        elif student_level in allowed_levels:
            confirmed_checks += 1
            reasons.append(f"Degree level ({profile.degree}) matches listed requirements.")
        else:
            # Check for "currently enrolled" / PhD-only strict mismatches
            strict_phd_only = allowed_levels == {"phd"}
            strict_masters_plus = allowed_levels == {"masters"} or allowed_levels == {"masters", "phd"}
            if strict_phd_only or (strict_masters_plus and student_level == "bachelors"):
                failed_checks += 1
                reasons.append(
                    f"Degree level mismatch: student has '{profile.degree}', while listing specifies {', '.join(sorted(allowed_levels))}."
                )
            else:
                unclear_checks += 1
                reasons.append("Degree requirements partially overlap; verify specific branch/program rules.")
    else:
        unclear_checks += 1

    # 3. Explicit citizenship / work-authorization restrictions
    low_elig = elig_text.lower()
    if any(k in low_elig for k in ("us citizen only", "citizenship required", "security clearance required")):
        reasons.append(f"Contains strict authorization/citizenship restriction: '{elig_text[:180]}'.")
        if not profile.preferred_locations:
            unclear_checks += 1

    if failed_checks > 0:
        return EligibilityResult(status="Not eligible", reasons=reasons, education_fit_ratio=0.0)

    if confirmed_checks >= 1 and unclear_checks == 0:
        return EligibilityResult(status="Eligible", reasons=reasons, education_fit_ratio=1.0)

    if confirmed_checks >= 1:
        return EligibilityResult(status="Potentially eligible", reasons=reasons, education_fit_ratio=0.8)

    if not reasons:
        reasons.append("No explicit degree or graduation-year restrictions stated on the listing.")
    return EligibilityResult(status="Eligibility unclear", reasons=reasons, education_fit_ratio=0.6)
