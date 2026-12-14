"""Live internship verification engine (Open / Closed / Unverified)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List, Optional

from core.tinyagent_engine import TinyAgentEngine
from core.tinyfetch_engine import TinyFetchEngine
from database.models import InternshipListing
from utils.date_utils import days_until_deadline, is_timestamp_fresh, utc_now_iso

CLOSURE_PHRASES = (
    "no longer accepting applications",
    "position has been filled",
    "this job has closed",
    "job is no longer available",
    "posting has expired",
    "application closed",
    "role is filled",
    "page not found",
    "404",
)


def evaluate_verification_evidence(evidence: Dict[str, Any], *, deadline: str = "Not stated") -> tuple[str, str]:
    """Determine (Open | Closed | Unverified, verification_notes) from page evidence."""
    days_left = days_until_deadline(deadline)
    if days_left is not None and days_left < 0:
        return "Closed", f"Application deadline ({deadline}) has passed."

    if not evidence:
        return "Unverified", "No live verification evidence available."

    if evidence.get("access_blocked"):
        return "Unverified", "Site gated by CAPTCHA or login wall; marked Unverified."

    closure_notice = str(evidence.get("closure_notice") or "").strip()
    excerpt = str(evidence.get("evidence_excerpt") or "").lower()
    raw_status = str(evidence.get("verification_status") or "").strip().lower()
    combined = f"{closure_notice.lower()} {excerpt}"

    if any(phrase in combined for phrase in CLOSURE_PHRASES) or raw_status == "closed":
        reason = closure_notice or "Explicit closure notice detected on listing page."
        return "Closed", reason

    page_available = evidence.get("page_available")
    apply_present = evidence.get("apply_button_present")

    if page_available is False:
        # Inaccessible page is NOT automatically closed (could be temporary outage or geo/bot block).
        return "Unverified", str(evidence.get("notes") or "Listing page could not be reached during verification.")

    if apply_present is True and page_available is True:
        return "Open", "Verified active listing page with working Apply option."

    if raw_status == "open" and apply_present is not False:
        return "Open", "Listing confirmed open during TinyAgent revisit."

    return "Unverified", str(evidence.get("notes") or "Page loaded, but active application availability was inconclusive.")


class VerificationEngine:
    """Revisits shortlisted internship URLs (Fetch first, TinyAgent selectively) to verify live status."""

    def __init__(
        self,
        agent_engine: TinyAgentEngine,
        *,
        fetch_engine: Optional[TinyFetchEngine] = None,
        ttl_minutes: int = 60,
        max_workers: int = 3,
    ) -> None:
        self.agent_engine = agent_engine
        self.fetch_engine = fetch_engine
        self.ttl_minutes = ttl_minutes
        self.max_workers = max(1, min(5, max_workers))

    def verify_one(self, listing: InternshipListing, *, force: bool = False) -> InternshipListing:
        if not force and listing.verification_status in ("Open", "Closed") and is_timestamp_fresh(listing.last_verified_at, self.ttl_minutes):
            return listing

        target_url = listing.preferred_source or listing.source_url or listing.apply_url
        if not target_url:
            listing.verification_status = "Unverified"
            listing.verification_notes = "Missing listing URL."
            listing.last_verified_at = utc_now_iso()
            return listing

        evidence = self.fetch_engine.verify_listing_via_fetch(target_url) if self.fetch_engine else None
        if evidence is None:
            evidence = self.agent_engine.verify_listing_page(target_url)
        status, notes = evaluate_verification_evidence(evidence, deadline=listing.deadline)
        listing.verification_status = status
        listing.verification_notes = notes
        listing.last_verified_at = utc_now_iso()
        return listing

    def verify_shortlist(
        self,
        listings: List[InternshipListing],
        *,
        max_to_verify: int = 6,
        force: bool = False,
    ) -> List[InternshipListing]:
        if not listings:
            return []
        shortlist = listings[:max_to_verify]
        rest = listings[max_to_verify:]

        verified_map: Dict[str, InternshipListing] = {}
        with ThreadPoolExecutor(max_workers=min(self.max_workers, len(shortlist))) as pool:
            futs = {pool.submit(self.verify_one, item, force=force): item.id for item in shortlist}
            for fut in as_completed(futs):
                lid = futs[fut]
                try:
                    res = fut.result()
                    verified_map[lid] = res
                except Exception as exc:
                    orig = next(x for x in shortlist if x.id == lid)
                    orig.verification_status = "Unverified"
                    orig.verification_notes = f"Verification error: {exc}"
                    orig.last_verified_at = utc_now_iso()
                    verified_map[lid] = orig

        ordered_shortlist = [verified_map[item.id] for item in shortlist]
        for item in rest:
            # Check deadline deterministically even if not revisited live.
            days_left = days_until_deadline(item.deadline)
            if days_left is not None and days_left < 0:
                item.verification_status = "Closed"
                item.verification_notes = f"Deadline ({item.deadline}) has passed."
                item.last_verified_at = utc_now_iso()
        return [*ordered_shortlist, *rest]
