"""TinyAgent browser automation engine for career portals and individual job pages."""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from core.tinyfish_client import TinyFishCallResult, TinyFishClient, validate_tinyfish_output_schema
from core.tinysearch_engine import CandidateListing
from utils.logger import get_logger
from utils.security import sanitize_untrusted_text, validate_external_url

logger = get_logger(__name__)

INTERNSHIP_PAGE_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "page_status": {"type": "string"},
        "listings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "company": {"type": "string"},
                    "role_title": {"type": "string"},
                    "employment_type": {"type": "string"},
                    "location": {"type": "string"},
                    "work_mode": {"type": "string"},
                    "duration": {"type": "string"},
                    "stipend": {"type": "string"},
                    "eligibility": {"type": "string"},
                    "degree_requirements": {"type": "array", "items": {"type": "string"}},
                    "graduation_year_requirements": {"type": "array", "items": {"type": "string"}},
                    "skills_required": {"type": "array", "items": {"type": "string"}},
                    "preferred_skills": {"type": "array", "items": {"type": "string"}},
                    "responsibilities": {"type": "array", "items": {"type": "string"}},
                    "posting_date": {"type": "string"},
                    "deadline": {"type": "string"},
                    "apply_url": {"type": "string"},
                    "listing_url": {"type": "string"},
                    "official_company_url": {"type": "string"},
                    "is_open": {"type": "boolean"},
                    "status_text": {"type": "string"},
                    "description_excerpt": {"type": "string"},
                },
                "required": ["company", "role_title"],
            },
        },
    },
    "required": ["page_status", "listings"],
}

VERIFICATION_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "page_available": {"type": "boolean"},
        "verification_status": {"type": "string"},
        "apply_button_present": {"type": "boolean"},
        "closure_notice": {"type": "string"},
        "access_blocked": {"type": "boolean"},
        "evidence_excerpt": {"type": "string"},
    },
    "required": ["page_available", "verification_status"],
}

for _schema_name, _schema_def in (
    ("INTERNSHIP_PAGE_SCHEMA", INTERNSHIP_PAGE_SCHEMA),
    ("VERIFICATION_SCHEMA", VERIFICATION_SCHEMA),
):
    _ok_schema, _schema_err = validate_tinyfish_output_schema(_schema_def)
    if not _ok_schema:
        raise ValueError(f"Invalid {_schema_name}: {_schema_err}")


@dataclass
class AgentVisitOutcome:
    candidate: CandidateListing
    ok: bool
    extracted_items: List[Dict[str, Any]] = field(default_factory=list)
    error_message: str = ""
    error_code: str = ""
    blocked_reason: str = ""
    run_id: str = ""
    duration_ms: int = 0
    source_channel: str = "agent"  # agent | fetch


class TinyAgentEngine:
    """Runs TinyAgent browser sessions selectively with bounded concurrency and anti-block compliance."""

    def __init__(self, client: TinyFishClient, *, max_workers: int = 3) -> None:
        self.client = client
        self.max_workers = max(1, min(6, int(max_workers)))

    @staticmethod
    def _build_extraction_goal(candidate: CandidateListing, role_hints: List[str]) -> str:
        roles_str = ", ".join(role_hints[:3]) if role_hints else "internship / trainee / co-op"
        status_note = "Set page_status to one of: 'accessible', 'closed', 'login_required', 'captcha_blocked', or 'error'."
        if candidate.source_type == "Official Career Page" or candidate.position == 0:
            return (
                f"Navigate this career or job listing page. If this is a career portal with multiple roles, "
                f"filter or search for internships/trainee/co-op positions (especially matching: {roles_str}), "
                f"scroll or paginate up to 2 pages if needed, and extract up to 5 open internship listings. "
                f"If a CAPTCHA, login gate, or bot block appears, stop immediately and set page_status='captcha_blocked' "
                f"or 'login_required' without attempting to bypass it. {status_note} "
                f"Include a concise factual description_excerpt for each listing. "
                f"Only extract facts explicitly shown on the page; use 'Not stated' for missing stipend, duration, or deadline. "
                f"Return JSON matching output_schema."
            )
        return (
            "Inspect this job listing page. Scroll to load full job requirements and application details. "
            f"Do NOT bypass any login wall or CAPTCHA; if blocked, set page_status accordingly and stop. {status_note} "
            "Extract the company, exact role title, employment type, location, work mode, duration, stipend/compensation, "
            "eligibility restrictions (keep exact wording), degree and graduation year requirements, required skills, "
            "preferred skills, responsibilities, description_excerpt, posting date, deadline, apply button URL, "
            "and whether the position is currently open or closed. Use 'Not stated' for any unmentioned field. "
            "Return JSON matching output_schema."
        )

    @staticmethod
    def _coerce_agent_payload(data: Any) -> Dict[str, Any]:
        """Coerce TinyAgent result payloads (dict, JSON string, or list) into a canonical dict."""
        if isinstance(data, dict):
            return data
        if isinstance(data, list):
            return {"page_status": "accessible", "listings": [x for x in data if isinstance(x, dict)]}
        if isinstance(data, str) and data.strip():
            text = data.strip()
            fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE)
            if fence:
                text = fence.group(1).strip()
            try:
                parsed = json.loads(text)
                if isinstance(parsed, dict):
                    return parsed
                if isinstance(parsed, list):
                    return {"page_status": "accessible", "listings": [x for x in parsed if isinstance(x, dict)]}
            except json.JSONDecodeError:
                pass
        return {}

    @staticmethod
    def _detect_access_block(payload: Dict[str, Any], error_msg: str) -> str:
        page_status = str(payload.get("page_status") or "").lower()
        if page_status in {"captcha_blocked", "login_required"}:
            return page_status
        combined = f"{page_status} {error_msg}".lower()
        if any(k in combined for k in ("captcha", "cloudflare", "verify you are human", "bot protection")):
            return "captcha_blocked"
        if any(k in combined for k in ("sign in to view", "login required", "authentication required")):
            return "login_required"
        return ""

    def _build_outcome_from_result(self, candidate: CandidateListing, res: TinyFishCallResult) -> AgentVisitOutcome:
        if not res.ok:
            blocked = self._detect_access_block({}, res.error_message)
            return AgentVisitOutcome(
                candidate=candidate,
                ok=False,
                error_message=res.error_message,
                error_code=res.error_code,
                blocked_reason=blocked,
                run_id=res.run_id,
                duration_ms=res.duration_ms,
                source_channel="agent",
            )

        raw = self._coerce_agent_payload(res.data)
        blocked = self._detect_access_block(raw, "")
        if blocked:
            return AgentVisitOutcome(
                candidate=candidate,
                ok=False,
                error_message=f"Site gated ({blocked}); skipped without bypassing.",
                error_code="PAGE_ACCESS_BLOCKED",
                blocked_reason=blocked,
                run_id=res.run_id,
                duration_ms=res.duration_ms,
                source_channel="agent",
            )

        listings = raw.get("listings")
        if not isinstance(listings, list):
            if any(raw.get(k) for k in ("role_title", "title", "job_title", "company", "company_name")):
                listings = [raw]
            else:
                listings = []

        sanitized_items: List[Dict[str, Any]] = []
        for item in listings:
            if not isinstance(item, dict):
                continue
            item_copy = dict(item)
            raw_desc = item_copy.get("description_excerpt") or item_copy.get("description") or item_copy.get("job_description")
            if raw_desc:
                item_copy["description_excerpt"] = sanitize_untrusted_text(str(raw_desc), max_chars=4000)
            sanitized_items.append(item_copy)

        return AgentVisitOutcome(
            candidate=candidate,
            ok=True,
            extracted_items=sanitized_items,
            run_id=res.run_id,
            duration_ms=res.duration_ms,
            source_channel="agent",
        )

    def visit_candidate(self, candidate: CandidateListing, *, role_hints: List[str]) -> AgentVisitOutcome:
        ok, safe_url, reason = validate_external_url(candidate.url)
        if not ok:
            return AgentVisitOutcome(
                candidate=candidate,
                ok=False,
                error_message=f"Rejected URL: {reason}",
                error_code="INVALID_URL",
            )

        goal = self._build_extraction_goal(candidate, role_hints)
        res = self.client.run_agent(
            url=safe_url,
            goal=goal,
            browser_profile="lite",
            output_schema=INTERNSHIP_PAGE_SCHEMA,
            use_streaming=True,
        )
        return self._build_outcome_from_result(candidate, res)

    def visit_candidates(
        self,
        candidates: List[CandidateListing],
        *,
        role_hints: List[str],
        max_visits: int = 10,
        on_progress: Optional[Callable[[int, int, AgentVisitOutcome], None]] = None,
    ) -> List[AgentVisitOutcome]:
        subset = candidates[:max_visits]
        if not subset:
            return []

        outcomes: List[AgentVisitOutcome] = []
        total = len(subset)
        with ThreadPoolExecutor(max_workers=min(self.max_workers, total)) as pool:
            future_map = {pool.submit(self.visit_candidate, cand, role_hints=role_hints): cand for cand in subset}
            completed = 0
            for fut in as_completed(future_map):
                completed += 1
                try:
                    outcome = fut.result()
                except Exception as exc:
                    cand = future_map[fut]
                    outcome = AgentVisitOutcome(
                        candidate=cand,
                        ok=False,
                        error_message=str(exc),
                        error_code="AGENT_ERROR",
                    )
                outcomes.append(outcome)
                if on_progress:
                    on_progress(completed, total, outcome)
        return outcomes

    def verify_listing_page(self, url: str) -> Dict[str, Any]:
        """Revisit an internship URL via TinyAgent to verify whether it is Open, Closed, or Unverified."""
        ok, safe_url, reason = validate_external_url(url)
        if not ok:
            return {
                "verification_status": "Unverified",
                "notes": f"Invalid URL for verification: {reason}",
            }

        goal = (
            "Check whether this internship posting is currently accepting applications. "
            "Do NOT bypass any login wall or CAPTCHA; if blocked, set access_blocked=true and verification_status='Unverified'. "
            "Look for an active Apply button/form versus explicit closure messages such as 'no longer accepting applications', "
            "'position filled', 'job closed', or 'expired'. Return JSON matching output_schema."
        )
        res = self.client.run_agent(
            url=safe_url,
            goal=goal,
            browser_profile="lite",
            output_schema=VERIFICATION_SCHEMA,
            use_streaming=False,
        )
        if not res.ok:
            return {
                "verification_status": "Unverified",
                "notes": f"Verification inconclusive: {res.error_message}",
            }
        data = self._coerce_agent_payload(res.data)
        if data.get("access_blocked"):
            return {
                "verification_status": "Unverified",
                "notes": "Page requires login or CAPTCHA verification; status marked Unverified.",
            }
        return data
