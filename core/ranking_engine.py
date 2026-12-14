"""Ranking and sorting engine keeping eligibility independent of match score."""

from __future__ import annotations

from typing import List

from database.models import InternshipListing, StudentProfile
from utils.date_utils import parse_to_iso_date

_ELIGIBILITY_PRIORITY = {
    "Eligible": 0,
    "Potentially eligible": 1,
    "Eligibility unclear": 2,
    "Not eligible": 3,
}

_VERIFICATION_PRIORITY = {
    "Open": 0,
    "Unverified": 1,
    "Closed": 2,
}


def rank_internships(
    listings: List[InternshipListing],
    *,
    profile: Optional[StudentProfile] = None,
    sort_by: str = "highest_match",
    target_companies: Optional[List[str]] = None,
) -> List[InternshipListing]:
    """Sort and rank internships cleanly without hiding eligibility constraints."""
    targets_lower = {c.lower().strip() for c in (target_companies or (profile.preferred_companies if profile else [])) if c.strip()}

    def _is_target(item: InternshipListing) -> int:
        if not targets_lower:
            return 1
        comp = item.company.lower()
        return 0 if any(t in comp or comp in t for t in targets_lower) else 1

    if sort_by == "company_name":
        return sorted(listings, key=lambda x: (x.company.lower(), -x.match_score))

    if sort_by == "most_recent":
        return sorted(
            listings,
            key=lambda x: (
                x.posting_date != "Not stated",
                parse_to_iso_date(x.posting_date) or x.retrieved_at or "",
                x.match_score,
            ),
            reverse=True,
        )

    if sort_by == "nearest_deadline":
        def _dl_key(x: InternshipListing):
            iso = parse_to_iso_date(x.deadline)
            if iso:
                return (0, iso, -x.match_score)
            if x.deadline == "Rolling":
                return (1, "9999-12-31", -x.match_score)
            return (2, "9999-12-31", -x.match_score)

        return sorted(listings, key=_dl_key)

    # Default: highest_match
    # Keep explicitly "Not eligible" and "Closed" listings ranked below open/eligible opportunities.
    return sorted(
        listings,
        key=lambda x: (
            1 if x.verification_status == "Closed" else 0,
            1 if x.eligibility_status == "Not eligible" else 0,
            _is_target(x) if (profile and profile.search_mode == "hybrid") else 0,
            -x.match_score,
            _ELIGIBILITY_PRIORITY.get(x.eligibility_status, 2),
            _VERIFICATION_PRIORITY.get(x.verification_status, 1),
        ),
    )
