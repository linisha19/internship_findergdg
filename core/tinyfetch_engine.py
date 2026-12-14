"""TinyFetch engine for low-cost Markdown retrieval before selective TinyAgent escalation."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlparse

from core.skill_extractor import extract_skills_from_text
from core.tinyagent_engine import AgentVisitOutcome
from core.tinyfish_client import TinyFishClient
from core.tinysearch_engine import CandidateListing
from utils.logger import get_logger
from utils.security import sanitize_untrusted_text, validate_external_url

logger = get_logger(__name__)

_JS_SHELL_MARKERS = (
    "enable javascript",
    "javascript is required",
    "please enable js",
    "you need to enable javascript",
    "loading...",
    "__next_data__",
)

_BLOCK_MARKERS = (
    "verify you are human",
    "checking your browser",
    "cloudflare ray id",
    "attention required! | cloudflare",
    "captcha",
    "recaptcha",
    "hcaptcha",
    "bot protection",
)

_LOGIN_MARKERS = (
    "sign in to view",
    "log in to continue",
    "login required",
    "authentication required",
    "create an account to view",
)

_CLOSURE_MARKERS = (
    "no longer accepting applications",
    "position has been filled",
    "this job has closed",
    "job is no longer available",
    "posting has expired",
    "the job you are looking for is no longer open",
    "role is filled",
)

_APPLY_MARKERS = (
    "apply for this job",
    "apply now",
    "submit application",
    "#app",
    "/apply",
    "application form",
)

_NON_ESCALATABLE_FETCH_ERRORS = (
    "page_not_found",
    "not_found",
    "404",
    "bot_blocked",
    "blocked",
    "forbidden",
    "403",
    "401",
    "gone",
    "410",
)

_SKIP_AGENT_DOMAINS = (
    "linkedin.com",
    "indeed.com",
    "glassdoor.com",
    "ziprecruiter.com",
    "naukri.com",
)


@dataclass
class TinyFetchBatchResult:
    fetch_outcomes: List[AgentVisitOutcome] = field(default_factory=list)
    agent_candidates: List[CandidateListing] = field(default_factory=list)
    urls_attempted: int = 0
    fetch_succeeded: int = 0
    fetch_failed: int = 0
    extracted_via_fetch: int = 0
    escalated_to_agent: int = 0
    errors: List[str] = field(default_factory=list)
    fatal_error_code: str = ""


def _infer_company_from_url_or_candidate(url: str, candidate: CandidateListing) -> str:
    if candidate.target_company:
        return candidate.target_company
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().replace("www.", "")
    path_parts = [p for p in (parsed.path or "").split("/") if p]
    if any(ats in host for ats in ("greenhouse.io", "lever.co", "ashbyhq.com", "smartrecruiters.com", "workable.com")):
        if path_parts:
            slug = path_parts[0].replace("-", " ").replace("_", " ").strip()
            if slug and slug.lower() not in {"jobs", "job", "careers", "boards"}:
                return slug.title()
    parts = [p for p in host.split(".") if p not in {"www", "careers", "jobs", "boards", "apply", "com", "org", "io", "ai", "co", "uk", "in"}]
    return parts[0].title() if parts else ""


def _extract_heading_title(markdown_text: str, page_title: Optional[str], fallback_title: str) -> str:
    for line in (markdown_text or "").splitlines():
        s = line.strip()
        if s.startswith("#"):
            heading = re.sub(r"^#+\s*", "", s).strip()
            heading = re.sub(r"\s*[\*\[\]]+\s*", " ", heading).strip()
            if 4 <= len(heading) <= 140 and heading.lower() not in {"careers", "jobs", "open positions", "menu"}:
                return heading
    if page_title and page_title.strip():
        # Strip trailing site suffix like "Software Intern - Acme | Greenhouse"
        cleaned = re.split(r"\s+[|\-]\s+(?:Greenhouse|Lever|Ashby|Workday|SmartRecruiters|LinkedIn|Wellfound)\b", page_title.strip(), maxsplit=1)[0]
        if len(cleaned.strip()) >= 4:
            return cleaned.strip()
    return fallback_title


def _extract_field_line(text: str, labels: tuple[str, ...]) -> str:
    for line in (text or "").splitlines():
        s = re.sub(r"[*_`]+", "", line).strip()
        if not s or len(s) > 180:
            continue
        for lbl in labels:
            m = re.match(rf"^(?:{lbl})\s*[:\-]\s*(.+)$", s, re.IGNORECASE)
            if m:
                val = m.group(1).strip()
                if val:
                    return val[:160]
    return ""


def _extract_location_from_markdown(text: str) -> str:
    explicit = _extract_field_line(text, ("location", "locations", "office", "work location", "city"))
    if explicit:
        return explicit
    lines = [re.sub(r"[*_`#]+", "", ln).strip() for ln in (text or "").splitlines()[:12]]
    for ln in lines:
        if not ln or len(ln) > 80:
            continue
        if re.search(r"\b(remote|hybrid|onsite|united states|india|canada|uk|london|new york|san francisco|san mateo|seattle|austin|chicago|bengaluru|bangalore)\b", ln, re.IGNORECASE):
            if any(sep in ln for sep in (",", "|", "/")) or ln.lower() in {"remote", "hybrid", "onsite"}:
                return ln
    return ""


def _extract_stipend_from_markdown(text: str) -> str:
    explicit = _extract_field_line(text, ("stipend", "compensation", "salary", "pay", "pay range", "hourly rate"))
    if explicit:
        return explicit
    m = re.search(
        r"(\$\s?\d{2,3}(?:,\d{3})*(?:\s*[-to]+\s*\$?\d{2,3}(?:,\d{3})*)?(?:\s*/\s*(?:hr|hour|mo|month|yr|year))?|"
        r"(?:USD|INR|EUR|GBP|Rs\.?)\s?\d{2,6}(?:,\d{3})*(?:\s*/\s*(?:hr|hour|mo|month))?)",
        text or "",
        re.IGNORECASE,
    )
    return m.group(1).strip() if m else ""


def _extract_duration_from_markdown(text: str) -> str:
    explicit = _extract_field_line(text, ("duration", "internship duration", "term", "length"))
    if explicit:
        return explicit
    m = re.search(r"\b(\d{1,2}\s*(?:-\s*\d{1,2}\s*)?(?:weeks?|months?))\b", text or "", re.IGNORECASE)
    return m.group(1).strip() if m else ""


def _extract_deadline_from_markdown(text: str) -> str:
    explicit = _extract_field_line(text, ("deadline", "application deadline", "apply by", "closing date"))
    if explicit:
        return explicit
    if re.search(r"\brolling\s+basis\b", text or "", re.IGNORECASE):
        return "Rolling"
    return ""


def _is_multi_job_portal_page(candidate: CandidateListing, text: str, links: List[str]) -> bool:
    low = (text or "").lower()
    job_links = [
        lnk for lnk in (links or [])
        if any(tok in lnk.lower() for tok in ("/jobs/", "/job/", "/positions/", "/careers/", "gh_jid="))
    ]
    has_single_jd_markers = any(
        tok in low
        for tok in ("about the role", "responsibilities", "qualifications", "what you'll do", "requirements", "who you are")
    )
    if (candidate.source_type == "Official Career Page" or candidate.position == 0) and not has_single_jd_markers:
        return True
    if len(job_links) >= 5 and not has_single_jd_markers:
        return True
    return False


class TinyFetchEngine:
    """Fetches candidate URLs with TinyFetch first, escalating selectively to TinyAgent only when needed."""

    def __init__(self, client: TinyFishClient) -> None:
        self.client = client

    def fetch_candidates(
        self,
        candidates: List[CandidateListing],
        *,
        purpose: Optional[str] = None,
        on_progress: Optional[Callable[[int, int, str], None]] = None,
    ) -> TinyFetchBatchResult:
        batch = TinyFetchBatchResult()
        if not candidates:
            return batch

        valid_candidates: List[CandidateListing] = []
        for cand in candidates:
            ok, norm_url, reason = validate_external_url(cand.url)
            if not ok:
                batch.fetch_failed += 1
                batch.errors.append(f"{cand.url}: Rejected URL ({reason})")
                continue
            cand.url = norm_url
            valid_candidates.append(cand)

        if not valid_candidates:
            return batch

        batch.urls_attempted = len(valid_candidates)
        res = self.client.fetch_contents(
            [c.url for c in valid_candidates],
            purpose=purpose or "Extract internship listing details from discovered URLs",
        )

        if not res.ok:
            batch.fetch_failed = len(valid_candidates)
            batch.errors.append(res.error_message)
            if res.error_code in {"AUTH_ERROR", "PAYMENT_REQUIRED", "PERMISSION_DENIED", "MISSING_CONFIG"}:
                batch.fatal_error_code = res.error_code
                return batch
            # Transient/unsupported Fetch failure: selectively allow Agent fallback
            batch.agent_candidates = list(valid_candidates)
            batch.escalated_to_agent = len(batch.agent_candidates)
            return batch

        raw_results = getattr(res.data, "results", []) or []
        raw_errors = getattr(res.data, "errors", []) or []

        by_url: Dict[str, Any] = {}
        for item in raw_results:
            u = getattr(item, "url", None) if not isinstance(item, dict) else item.get("url")
            fu = getattr(item, "final_url", None) if not isinstance(item, dict) else item.get("final_url")
            if u:
                by_url[str(u).rstrip("/")] = item
            if fu:
                by_url[str(fu).rstrip("/")] = item

        err_by_url: Dict[str, str] = {}
        for err_item in raw_errors:
            eu = getattr(err_item, "url", None) if not isinstance(err_item, dict) else err_item.get("url")
            em = getattr(err_item, "error", None) if not isinstance(err_item, dict) else err_item.get("error")
            if eu:
                err_by_url[str(eu).rstrip("/")] = str(em or "Fetch error")

        total = len(valid_candidates)
        for idx, cand in enumerate(valid_candidates, start=1):
            key = cand.url.rstrip("/")
            fetched = by_url.get(key)
            if fetched is None:
                batch.fetch_failed += 1
                err_msg = err_by_url.get(key, "No fetch content returned")
                err_low = err_msg.lower()
                batch.errors.append(f"{cand.url}: {err_msg}")
                is_dead_or_blocked = any(tok in err_low for tok in _NON_ESCALATABLE_FETCH_ERRORS)
                is_gated_board = any(dom in cand.source_domain.lower() for dom in _SKIP_AGENT_DOMAINS)
                if is_dead_or_blocked or is_gated_board:
                    batch.fetch_outcomes.append(
                        AgentVisitOutcome(
                            candidate=cand,
                            ok=False,
                            error_message=f"Fetch skipped escalation ({err_msg}).",
                            error_code="PAGE_UNAVAILABLE" if "not_found" in err_low or "404" in err_low else "PAGE_ACCESS_BLOCKED",
                            blocked_reason="bot_blocked" if "bot" in err_low or is_gated_board else "",
                            source_channel="fetch",
                        )
                    )
                    if on_progress:
                        on_progress(idx, total, f"Skipped unavailable/blocked URL ({cand.source_domain})")
                else:
                    batch.agent_candidates.append(cand)
                    batch.escalated_to_agent += 1
                    if on_progress:
                        on_progress(idx, total, f"Fetch inconclusive ({cand.source_domain}); queued for TinyAgent")
                continue

            text = (getattr(fetched, "text", None) if not isinstance(fetched, dict) else fetched.get("text")) or ""
            page_title = (getattr(fetched, "title", None) if not isinstance(fetched, dict) else fetched.get("title")) or ""
            final_url = (getattr(fetched, "final_url", None) if not isinstance(fetched, dict) else fetched.get("final_url")) or cand.url
            links = (getattr(fetched, "links", None) if not isinstance(fetched, dict) else fetched.get("links")) or []
            low = text.lower()

            if any(m in low for m in _BLOCK_MARKERS):
                batch.fetch_failed += 1
                batch.fetch_outcomes.append(
                    AgentVisitOutcome(
                        candidate=cand,
                        ok=False,
                        error_message="Site gated (captcha_blocked); skipped without bypassing.",
                        error_code="PAGE_ACCESS_BLOCKED",
                        blocked_reason="captcha_blocked",
                        source_channel="fetch",
                    )
                )
                if on_progress:
                    on_progress(idx, total, f"Fetch detected CAPTCHA gate on {cand.source_domain}; skipped")
                continue

            if any(m in low for m in _LOGIN_MARKERS) and len(text.strip()) < 600:
                batch.fetch_failed += 1
                batch.fetch_outcomes.append(
                    AgentVisitOutcome(
                        candidate=cand,
                        ok=False,
                        error_message="Site gated (login_required); skipped without bypassing.",
                        error_code="PAGE_ACCESS_BLOCKED",
                        blocked_reason="login_required",
                        source_channel="fetch",
                    )
                )
                if on_progress:
                    on_progress(idx, total, f"Fetch detected login gate on {cand.source_domain}; skipped")
                continue

            if len(text.strip()) < 220 or any(m in low for m in _JS_SHELL_MARKERS) or _is_multi_job_portal_page(cand, text, list(links)):
                is_gated_board = any(dom in cand.source_domain.lower() for dom in _SKIP_AGENT_DOMAINS)
                if is_gated_board:
                    batch.fetch_failed += 1
                    batch.fetch_outcomes.append(
                        AgentVisitOutcome(
                            candidate=cand,
                            ok=False,
                            error_message="Job board requires login/browser gate; skipped to conserve TinyAgent credits.",
                            error_code="PAGE_ACCESS_BLOCKED",
                            blocked_reason="login_required",
                            source_channel="fetch",
                        )
                    )
                    if on_progress:
                        on_progress(idx, total, f"Skipped gated job board ({cand.source_domain})")
                else:
                    batch.agent_candidates.append(cand)
                    batch.escalated_to_agent += 1
                    if on_progress:
                        on_progress(idx, total, f"Page requires browser interaction ({cand.source_domain}); queued for TinyAgent")
                continue

            batch.fetch_succeeded += 1
            role_title = _extract_heading_title(text, page_title, cand.title)
            company = _infer_company_from_url_or_candidate(final_url, cand)
            location = _extract_location_from_markdown(text)
            stipend = _extract_stipend_from_markdown(text)
            duration = _extract_duration_from_markdown(text)
            deadline = _extract_deadline_from_markdown(text)
            skills_found = extract_skills_from_text(f"{role_title}\n{text}")
            is_closed = any(m in low for m in _CLOSURE_MARKERS)
            apply_links = [
                str(lnk) for lnk in links
                if any(tok in str(lnk).lower() for tok in ("apply", "#app", "application"))
            ]
            apply_url = apply_links[0] if apply_links else final_url
            is_open_flag: Optional[bool] = False if is_closed else (True if (apply_links or any(m in low for m in _APPLY_MARKERS)) else None)

            item_dict: Dict[str, Any] = {
                "company": company or "Not stated",
                "role_title": role_title,
                "employment_type": "Internship" if "intern" in f"{role_title} {text[:400]}".lower() else "",
                "location": location or "Not stated",
                "duration": duration or "Not stated",
                "stipend": stipend or "Not stated",
                "deadline": deadline or "Not stated",
                "skills_required": skills_found,
                "apply_url": apply_url,
                "listing_url": final_url,
                "is_open": is_open_flag,
                "status_text": "Closed" if is_closed else ("Open" if is_open_flag else "Unverified"),
                "description_excerpt": sanitize_untrusted_text(text, max_chars=4000),
            }
            batch.fetch_outcomes.append(
                AgentVisitOutcome(
                    candidate=cand,
                    ok=True,
                    extracted_items=[item_dict],
                    duration_ms=int(getattr(fetched, "latency_ms", 0) or 0),
                    source_channel="fetch",
                )
            )
            batch.extracted_via_fetch += 1
            if on_progress:
                on_progress(idx, total, f"Extracted '{role_title}' from {cand.source_domain} via TinyFetch")

        return batch

    def verify_listing_via_fetch(self, url: str) -> Optional[Dict[str, Any]]:
        """Attempt lightweight open/closed verification using TinyFetch before falling back to TinyAgent."""
        ok, safe_url, _ = validate_external_url(url)
        if not ok:
            return None
        res = self.client.fetch_contents([safe_url], purpose="Verify whether internship posting is open or closed")
        if not res.ok:
            return None
        results = getattr(res.data, "results", []) or []
        if not results:
            return None
        fetched = results[0]
        text = (getattr(fetched, "text", None) if not isinstance(fetched, dict) else fetched.get("text")) or ""
        links = (getattr(fetched, "links", None) if not isinstance(fetched, dict) else fetched.get("links")) or []
        if len(text.strip()) < 150:
            return None
        low = text.lower()
        if any(m in low for m in _BLOCK_MARKERS) or any(m in low for m in _LOGIN_MARKERS):
            return {"access_blocked": True, "verification_status": "Unverified"}
        if any(m in low for m in _CLOSURE_MARKERS):
            return {
                "page_available": True,
                "apply_button_present": False,
                "verification_status": "Closed",
                "closure_notice": "Explicit closure notice detected via TinyFetch.",
                "evidence_excerpt": sanitize_untrusted_text(text, max_chars=500),
            }
        has_apply = any(m in low for m in _APPLY_MARKERS) or any(
            any(tok in str(lnk).lower() for tok in ("apply", "#app")) for lnk in links
        )
        if has_apply:
            return {
                "page_available": True,
                "apply_button_present": True,
                "verification_status": "Open",
                "evidence_excerpt": sanitize_untrusted_text(text, max_chars=500),
            }
        return None
