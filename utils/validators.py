"""Input validation and normalization helpers."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Iterable, List, Tuple


def clean_string_list(values: Iterable[str] | str | None) -> List[str]:
    """Normalize a list or comma/newline-separated string into deduplicated non-empty strings."""
    if values is None:
        return []
    if isinstance(values, str):
        raw_items = re.split(r"[,;\n]+", values)
    else:
        raw_items = list(values)

    seen: set[str] = set()
    cleaned: List[str] = []
    for item in raw_items:
        text = re.sub(r"\s+", " ", str(item or "")).strip()
        if not text:
            continue
        key = text.casefold()
        if key not in seen:
            seen.add(key)
            cleaned.append(text)
    return cleaned


def validate_email(email: str) -> Tuple[bool, str]:
    if not email or not email.strip():
        return True, ""
    pattern = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
    if not pattern.match(email.strip()):
        return False, "Please enter a valid email address (or leave it blank)."
    return True, ""


def validate_graduation_year(year: int | str | None) -> Tuple[bool, int | None, str]:
    if year is None or str(year).strip() == "":
        return False, None, "Graduation year is required."
    try:
        yr = int(year)
    except (TypeError, ValueError):
        return False, None, "Graduation year must be a 4-digit integer."
    current_year = datetime.now().year
    if yr < current_year - 6 or yr > current_year + 8:
        return False, None, f"Graduation year must be between {current_year - 6} and {current_year + 8}."
    return True, yr, ""


def validate_student_profile_dict(profile: dict) -> Tuple[bool, List[str]]:
    """Validate required and optional student profile fields."""
    errors: List[str] = []
    skills = clean_string_list(profile.get("skills"))
    roles = clean_string_list(profile.get("preferred_roles"))
    degree = str(profile.get("degree") or "").strip()

    if not skills:
        errors.append("At least one skill is required.")
    if not roles:
        errors.append("At least one preferred internship role is required.")
    if not degree:
        errors.append("Degree / course is required.")

    ok_year, _, year_err = validate_graduation_year(profile.get("graduation_year"))
    if not ok_year:
        errors.append(year_err)

    ok_email, email_err = validate_email(str(profile.get("email") or ""))
    if not ok_email:
        errors.append(email_err)

    min_dur = profile.get("min_duration_months")
    if min_dur not in (None, "", 0):
        try:
            d = int(min_dur)
            if d < 1 or d > 24:
                errors.append("Minimum duration must be between 1 and 24 months.")
        except (TypeError, ValueError):
            errors.append("Minimum duration must be an integer.")

    min_stipend = profile.get("min_stipend")
    if min_stipend not in (None, "", 0):
        try:
            s = float(min_stipend)
            if s < 0:
                errors.append("Minimum stipend cannot be negative.")
        except (TypeError, ValueError):
            errors.append("Minimum stipend must be numeric.")

    return len(errors) == 0, errors
