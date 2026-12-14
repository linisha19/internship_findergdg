"""Deduplication engine across cross-posted boards, ATS IDs, canonical URLs, and descriptions."""

from __future__ import annotations

import re
from typing import Dict, List, Set
from urllib.parse import urlparse, urlunparse

from core.normalizer import canonical_role_key
from core.skill_extractor import deduplicate_skills
from database.models import InternshipListing

_SOURCE_PRIORITY = {
    "Official Career Page": 3,
    "Official ATS": 2,
    "Job Board": 1,
}


def canonicalize_url(url: str) -> str:
    """Strip tracking query params and fragments for canonical URL matching."""
    if not url:
        return ""
    parsed = urlparse(url.strip())
    path = parsed.path.rstrip("/") or "/"
    return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), path, "", "", ""))


def _token_set(text: str) -> Set[str]:
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    stop = {"the", "and", "for", "with", "this", "that", "you", "will", "are", "our", "intern", "internship"}
    return {w for w in words if len(w) > 2 and w not in stop}


def _jaccard(a: Set[str], b: Set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _are_locations_compatible_for_merge(loc_a: str, loc_b: str) -> bool:
    la = (loc_a or "Not stated").lower().strip()
    lb = (loc_b or "Not stated").lower().strip()
    if la == lb or la == "not stated" or lb == "not stated":
        return True
    # Keep distinct cities/countries separate unless one contains the other.
    return la in lb or lb in la


def _is_duplicate(existing: InternshipListing, candidate: InternshipListing) -> bool:
    # 1. Exact canonical URL match
    if canonicalize_url(existing.source_url) == canonicalize_url(candidate.source_url) and existing.source_url:
        return True

    # 2. Same ATS job ID on same company
    if existing.ats_job_id and candidate.ats_job_id and existing.ats_job_id == candidate.ats_job_id:
        if existing.company.lower() == candidate.company.lower():
            return True

    comp_a = existing.company.lower().strip()
    comp_b = candidate.company.lower().strip()
    if comp_a != comp_b:
        return False

    role_a = canonical_role_key(existing.role_title)
    role_b = canonical_role_key(candidate.role_title)

    # 3. Same normalized company + role + compatible location
    if role_a and role_a == role_b and _are_locations_compatible_for_merge(existing.location, candidate.location):
        return True

    # 4. High role token overlap + high description similarity + compatible location
    role_sim = _jaccard(_token_set(role_a), _token_set(role_b))
    desc_sim = _jaccard(_token_set(existing.description_excerpt), _token_set(candidate.description_excerpt))
    if role_sim >= 0.7 and desc_sim >= 0.78 and _are_locations_compatible_for_merge(existing.location, candidate.location):
        return True

    return False


def _merge_listings(primary: InternshipListing, secondary: InternshipListing) -> InternshipListing:
    """Merge duplicate listings, preserving all URLs and prioritizing official employer source."""
    p_rank = _SOURCE_PRIORITY.get(primary.source_type, 0)
    s_rank = _SOURCE_PRIORITY.get(secondary.source_type, 0)

    winner, loser = (secondary, primary) if s_rank > p_rank else (primary, secondary)

    merged_urls: List[str] = []
    for u in [*winner.all_source_urls, winner.source_url, *loser.all_source_urls, loser.source_url]:
        if u and u not in merged_urls:
            merged_urls.append(u)

    winner.all_source_urls = merged_urls
    winner.preferred_source = winner.source_url or winner.preferred_source

    winner.skills_required = deduplicate_skills([*winner.skills_required, *loser.skills_required])
    winner.preferred_skills = deduplicate_skills([*winner.preferred_skills, *loser.preferred_skills])
    winner.degree_requirements = list(dict.fromkeys([*winner.degree_requirements, *loser.degree_requirements]))
    winner.graduation_year_requirements = list(
        dict.fromkeys([*winner.graduation_year_requirements, *loser.graduation_year_requirements])
    )
    winner.responsibilities = list(dict.fromkeys([*winner.responsibilities, *loser.responsibilities]))[:8]

    for field_name in ("location", "work_mode", "duration", "stipend", "eligibility", "posting_date"):
        if getattr(winner, field_name) == "Not stated" and getattr(loser, field_name) != "Not stated":
            setattr(winner, field_name, getattr(loser, field_name))

    if winner.deadline == "Not stated" and loser.deadline != "Not stated":
        winner.deadline = loser.deadline
        winner.deadline_type = loser.deadline_type

    if len(loser.description_excerpt) > len(winner.description_excerpt):
        winner.description_excerpt = loser.description_excerpt

    if winner.verification_status == "Unverified" and loser.verification_status != "Unverified":
        winner.verification_status = loser.verification_status

    winner.confidence = round(max(winner.confidence, loser.confidence), 3)
    return winner


def deduplicate_internships(listings: List[InternshipListing]) -> List[InternshipListing]:
    """Deduplicate internship listings while preserving genuinely distinct roles/locations."""
    unique: List[InternshipListing] = []
    for item in listings:
        matched_idx = None
        for idx, existing in enumerate(unique):
            if _is_duplicate(existing, item):
                matched_idx = idx
                break
        if matched_idx is not None:
            unique[matched_idx] = _merge_listings(unique[matched_idx], item)
        else:
            # Ensure all_source_urls includes source_url
            if item.source_url and item.source_url not in item.all_source_urls:
                item.all_source_urls.append(item.source_url)
            if not item.preferred_source:
                item.preferred_source = item.source_url
            unique.append(item)
    return unique
