"""Date parsing and ISO 8601 utilities."""

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Optional

_MONTH_PATTERN = re.compile(
    r"(?P<month>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
    r"\s+(?P<day>\d{1,2})(?:st|nd|rd|th)?(?:,?\s*(?P<year>\d{4}))?",
    re.IGNORECASE,
)
_ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_SLASH_DATE_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")

_MONTHS = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO 8601 format."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def parse_to_iso_date(raw: str | None) -> Optional[str]:
    """Attempt to extract and normalize a date string to YYYY-MM-DD."""
    if not raw or not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text or text.lower() in {"not stated", "n/a", "none", "unknown", "rolling", "tbd"}:
        return None

    iso_m = _ISO_DATE_RE.search(text)
    if iso_m:
        try:
            d = date.fromisoformat(iso_m.group(1))
            return d.isoformat()
        except ValueError:
            pass

    month_m = _MONTH_PATTERN.search(text)
    if month_m:
        month = _MONTHS.get(month_m.group("month").lower())
        day = int(month_m.group("day"))
        year_str = month_m.group("year")
        year = int(year_str) if year_str else datetime.now(timezone.utc).year
        if month:
            try:
                return date(year, month, day).isoformat()
            except ValueError:
                pass

    slash_m = _SLASH_DATE_RE.search(text)
    if slash_m:
        p1, p2, yr = int(slash_m.group(1)), int(slash_m.group(2)), int(slash_m.group(3))
        for m, d in ((p1, p2), (p2, p1)):
            try:
                return date(yr, m, d).isoformat()
            except ValueError:
                continue
    return None


def classify_deadline(raw_deadline: str | None) -> tuple[str, str]:
    """Return (normalized_deadline, deadline_type) conforming to project schema."""
    if not raw_deadline or not str(raw_deadline).strip():
        return "Not stated", "Not stated"
    text = str(raw_deadline).strip()
    lowered = text.lower()
    if any(k in lowered for k in ("rolling", "ongoing", "until filled", "open until", "continuous")):
        return "Rolling", "Rolling"
    iso = parse_to_iso_date(text)
    if iso:
        return iso, "Fixed"
    if lowered in {"not stated", "n/a", "unknown", "none"}:
        return "Not stated", "Not stated"
    return "Not stated", "Not stated"


def days_until_deadline(deadline_str: str | None) -> Optional[int]:
    """Compute days remaining until an ISO date deadline, or None if not fixed."""
    iso = parse_to_iso_date(deadline_str)
    if not iso:
        return None
    target = date.fromisoformat(iso)
    return (target - datetime.now(timezone.utc).date()).days


def is_timestamp_fresh(iso_ts: str | None, ttl_minutes: int = 60) -> bool:
    """Return True if an ISO timestamp is within ttl_minutes of now."""
    if not iso_ts:
        return False
    try:
        dt = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        age_seconds = (datetime.now(timezone.utc) - dt).total_seconds()
        return age_seconds <= ttl_minutes * 60
    except ValueError:
        return False
