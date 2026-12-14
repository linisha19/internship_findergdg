"""TinySearch integration for live internship and career-portal discovery."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, List, Optional
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from core.query_generator import SearchQuerySpec
from core.tinyfish_client import TinyFishClient
from utils.logger import get_logger
from utils.security import validate_external_url

logger = get_logger(__name__)

_TRACKING_PARAMS = frozenset(
    {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "ref", "source", "trk", "fbclid", "gclid"}
)


def normalize_candidate_url(url: str) -> str:
    """Canonicalize candidate URL for deduplication while preserving functional job ID query params."""
    if not url:
        return ""
    parsed = urlparse(url.strip())
    kept_qs = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=False) if k.lower() not in _TRACKING_PARAMS]
    path = parsed.path.rstrip("/") or "/"
    return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), path, "", urlencode(kept_qs), ""))

OFFICIAL_ATS_DOMAINS = (
    "greenhouse.io",
    "lever.co",
    "myworkdayjobs.com",
    "workday.com",
    "smartrecruiters.com",
    "ashbyhq.com",
    "icims.com",
    "jobvite.com",
    "bamboohr.com",
    "workable.com",
)

KNOWN_JOB_BOARDS = (
    "internshala.com",
    "wellfound.com",
    "linkedin.com",
    "indeed.com",
    "glassdoor.com",
    "unstop.com",
    "naukri.com",
    "ycombinator.com",
    "wayup.com",
    "handshake.com",
)

NOISE_DOMAINS = (
    "youtube.com",
    "youtu.be",
    "reddit.com",
    "quora.com",
    "pinterest.com",
    "wikipedia.org",
    "medium.com",
    "geeksforgeeks.org",
    "coursera.org",
    "udemy.com",
    "tiktok.com",
    "instagram.com",
    "facebook.com",
)


@dataclass
class CandidateListing:
    url: str
    title: str
    snippet: str
    source_domain: str
    source_type: str  # Official Career Page | Official ATS | Job Board
    source_reliability: str  # High | Medium | Standard
    mode_tag: str  # discover | target
    target_company: str = ""
    query_used: str = ""
    position: int = 0


@dataclass
class TinySearchBatchResult:
    candidates: List[CandidateListing] = field(default_factory=list)
    queries_submitted: int = 0
    queries_succeeded: int = 0
    queries_failed: int = 0
    errors: List[str] = field(default_factory=list)
    fatal_error_code: str = ""


def classify_source(url: str, target_company: str = "") -> tuple[str, str, str]:
    """Return (domain, source_type, source_reliability)."""
    host = (urlparse(url).hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]

    if any(ats in host for ats in OFFICIAL_ATS_DOMAINS):
        return host, "Official ATS", "High"
    if any(jb in host for jb in KNOWN_JOB_BOARDS):
        return host, "Job Board", "Medium"
    if host.startswith(("careers.", "jobs.", "talent.", "internships.")) or "/careers" in url.lower() or "/jobs" in url.lower():
        return host, "Official Career Page", "High"
    if target_company:
        comp_slug = "".join(ch for ch in target_company.lower() if ch.isalnum())
        if comp_slug and comp_slug in host.replace("-", ""):
            return host, "Official Career Page", "High"
    return host or "unknown", "Job Board", "Standard"


def is_candidate_relevant(url: str, title: str, snippet: str, mode_tag: str) -> bool:
    """Filter out obvious non-job noise and malformed links."""
    ok, _, _ = validate_external_url(url)
    if not ok:
        return False
    host = (urlparse(url).hostname or "").lower()
    if any(noise in host for noise in NOISE_DOMAINS):
        return False
    if url.lower().endswith((".pdf", ".png", ".jpg", ".jpeg", ".zip", ".mp4")):
        return False

    combined = f"{title} {snippet} {url}".lower()
    if mode_tag == "target":
        return any(
            k in combined
            for k in ("intern", "career", "job", "hiring", "opening", "position", "role", "apply", "talent", "trainee", "apprentice", "co-op")
        )
    return any(
        k in combined
        for k in ("intern", "internship", "trainee", "apprentice", "co-op", "coop", "student researcher", "summer analyst", "graduate engineer")
    )


class TinySearchEngine:
    """Executes TinySearch queries and returns prioritized, validated candidate URLs."""

    def __init__(self, client: TinyFishClient) -> None:
        self.client = client

    def discover_candidates(
        self,
        query_specs: List[SearchQuerySpec],
        *,
        on_log: Optional[Callable[[str], None]] = None,
    ) -> TinySearchBatchResult:
        batch = TinySearchBatchResult()
        seen_urls: set[str] = set()

        for spec in query_specs:
            # If user explicitly gave a direct company career URL, seed it immediately as a high-priority candidate.
            if spec.target_url:
                ok_url, norm_url, _ = validate_external_url(spec.target_url)
                dedup_key = normalize_candidate_url(norm_url)
                if ok_url and dedup_key not in seen_urls:
                    seen_urls.add(dedup_key)
                    dom, src_type, rel = classify_source(norm_url, spec.target_company)
                    batch.candidates.append(
                        CandidateListing(
                            url=norm_url,
                            title=f"{spec.target_company} Careers",
                            snippet="Direct company career portal provided by user",
                            source_domain=dom,
                            source_type=src_type,
                            source_reliability=rel,
                            mode_tag=spec.mode_tag,
                            target_company=spec.target_company,
                            query_used=spec.query,
                            position=0,
                        )
                    )

            batch.queries_submitted += 1
            if on_log:
                on_log(f"TinySearch: {spec.query}")

            res = self.client.search(
                query=spec.query,
                purpose=spec.purpose,
                location=spec.location,
                language="en",
                include_domains=spec.include_domains,
                exclude_domains="youtube.com,reddit.com,pinterest.com,quora.com",
            )
            if not res.ok:
                batch.queries_failed += 1
                batch.errors.append(f"Search failure ({res.error_code or 'ERROR'}) for '{spec.query}': {res.error_message}")
                if res.error_code in {"AUTH_ERROR", "PAYMENT_REQUIRED", "FREE_ALLOWANCE_EXHAUSTED", "MISSING_CONFIG"}:
                    batch.fatal_error_code = res.error_code
                    break
                continue

            batch.queries_succeeded += 1
            results = (res.data.get("results", []) if isinstance(res.data, dict) else getattr(res.data, "results", [])) or []
            for item in results:
                raw_url = (item.get("url") if isinstance(item, dict) else getattr(item, "url", "")) or ""
                ok, norm_url, _ = validate_external_url(raw_url)
                dedup_key = normalize_candidate_url(norm_url)
                if not ok or dedup_key in seen_urls:
                    continue
                title = (item.get("title") if isinstance(item, dict) else getattr(item, "title", "")) or ""
                snippet = (item.get("snippet") if isinstance(item, dict) else getattr(item, "snippet", "")) or ""
                if not is_candidate_relevant(norm_url, title, snippet, spec.mode_tag):
                    continue
                seen_urls.add(dedup_key)
                dom, src_type, rel = classify_source(norm_url, spec.target_company)
                pos_val = item.get("position", 0) if isinstance(item, dict) else getattr(item, "position", 0)
                batch.candidates.append(
                    CandidateListing(
                        url=norm_url,
                        title=title,
                        snippet=snippet,
                        source_domain=dom,
                        source_type=src_type,
                        source_reliability=rel,
                        mode_tag=spec.mode_tag,
                        target_company=spec.target_company,
                        query_used=spec.query,
                        position=int(pos_val or 0),
                    )
                )

        # Sort prioritizing Official Career Page & Official ATS, and target mode first
        priority_map = {"Official Career Page": 0, "Official ATS": 1, "Job Board": 2}
        batch.candidates.sort(
            key=lambda c: (
                0 if c.mode_tag == "target" else 1,
                priority_map.get(c.source_type, 3),
                c.position,
            )
        )
        return batch
