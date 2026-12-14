"""Normalization utilities for internship metadata, roles, locations, stipends, and dates."""

from __future__ import annotations

import re
from typing import Optional

from utils.date_utils import classify_deadline, parse_to_iso_date


def normalize_text(value: str | None, default: str = "Not stated") -> str:
    if not value or not isinstance(value, str):
        return default
    cleaned = re.sub(r"\s+", " ", value).strip()
    if not cleaned or cleaned.lower() in {"n/a", "none", "null", "unknown", "-", "tbd"}:
        return default
    return cleaned


def normalize_company_name(name: str | None) -> str:
    cleaned = normalize_text(name, default="Not stated")
    if cleaned == "Not stated":
        return cleaned
    cleaned = re.sub(r"\b(inc\.?|llc|ltd\.?|corp\.?|pvt\.?|limited)\b", "", cleaned, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", cleaned).strip(" ,.-") or "Not stated"


def normalize_role_title(title: str | None) -> str:
    return normalize_text(title, default="Not stated")


def canonical_role_key(title: str) -> str:
    """Normalized comparison key for deduplication."""
    low = (title or "").lower()
    low = re.sub(r"\b(summer|winter|spring|fall|202\d)\b", "", low)
    low = re.sub(r"[^a-z0-9\s]", " ", low)
    return " ".join(low.split())


def normalize_work_mode(raw_mode: str | None, location: str = "", description: str = "") -> str:
    combined = f"{raw_mode or ''} {location} {description[:500]}".lower()
    if any(k in combined for k in ("hybrid", "flexible hybrid")):
        return "Hybrid"
    if any(k in combined for k in ("remote", "work from home", "wfh", "anywhere")):
        return "Remote"
    if any(k in combined for k in ("on-site", "onsite", "in-office", "in person", "on site")):
        return "Onsite"
    if raw_mode and normalize_text(raw_mode) != "Not stated":
        return normalize_text(raw_mode)
    return "Not stated"


def normalize_location(raw_location: str | None) -> str:
    return normalize_text(raw_location, default="Not stated")


def normalize_duration(raw_duration: str | None) -> str:
    return normalize_text(raw_duration, default="Not stated")


def parse_duration_months(duration_str: str | None) -> Optional[float]:
    if not duration_str or duration_str == "Not stated":
        return None
    low = duration_str.lower()
    m_month = re.search(r"(\d+(?:\.\d+)?)\s*(?:-|to)?\s*(\d+(?:\.\d+)?)?\s*month", low)
    if m_month:
        return float(m_month.group(1))
    m_week = re.search(r"(\d+(?:\.\d+)?)\s*(?:-|to)?\s*(\d+(?:\.\d+)?)?\s*week", low)
    if m_week:
        return round(float(m_week.group(1)) / 4.3, 1)
    return None


def normalize_stipend(raw_stipend: str | None) -> str:
    return normalize_text(raw_stipend, default="Not stated")


def parse_stipend_monthly_value(stipend_str: str | None) -> Optional[float]:
    """Extract numeric stipend if stated (heuristic for sorting/filtering only)."""
    if not stipend_str or stipend_str == "Not stated":
        return None
    low = stipend_str.lower().replace(",", "")
    if "unpaid" in low:
        return 0.0
    m = re.search(r"(\d+(?:\.\d+)?)\s*(k)?", low)
    if not m:
        return None
    val = float(m.group(1))
    if m.group(2) == "k":
        val *= 1000.0
    if "/hr" in low or "per hour" in low or "hourly" in low:
        val *= 160.0
    elif "/wk" in low or "per week" in low or "weekly" in low:
        val *= 4.0
    return val


def normalize_posting_date(raw_date: str | None) -> str:
    iso = parse_to_iso_date(raw_date)
    return iso if iso else "Not stated"


def normalize_deadline(raw_deadline: str | None) -> tuple[str, str]:
    return classify_deadline(raw_deadline)
