"""Structured internship extraction, internship vs full-time classification, and provenance tracking."""

from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from core.llm_client import JobDescriptionAnalysisSchema, LLMClient
from core.normalizer import (
    normalize_company_name,
    normalize_deadline,
    normalize_duration,
    normalize_location,
    normalize_posting_date,
    normalize_role_title,
    normalize_stipend,
    normalize_text,
    normalize_work_mode,
)
from core.skill_extractor import deduplicate_skills, extract_skills_from_text
from core.tinyagent_engine import AgentVisitOutcome
from core.tinysearch_engine import classify_source
from database.models import InternshipListing
from utils.date_utils import utc_now_iso
from utils.security import sanitize_untrusted_text, validate_external_url

INTERNSHIP_TITLE_KEYWORDS = (
    "intern",
    "internship",
    "trainee",
    "apprentice",
    "graduate engineer",
    "summer analyst",
    "research intern",
    "student researcher",
    "co-op",
    "coop",
)

SENIOR_FULLTIME_KEYWORDS = (
    "senior ",
    "sr. ",
    "staff ",
    "principal ",
    "director",
    "vp ",
    "head of ",
    "lead engineer",
    "engineering manager",
    "architect",
    "3+ years",
    "5+ years",
    "7+ years",
)


def extract_ats_job_id(url: str) -> str:
    """Extract stable ATS job identifier from Greenhouse, Lever, Workday, or SmartRecruiters URLs."""
    if not url:
        return ""
    patterns = [
        re.compile(r"greenhouse\.io/.*/jobs/(\d+)", re.I),
        re.compile(r"jobs\.lever\.co/[^/]+/([0-9a-f\-]{8,})", re.I),
        re.compile(r"myworkdayjobs\.com/.*/([^/?#]+?)(?:\?|$)", re.I),
        re.compile(r"smartrecruiters\.com/[^/]+/(\d+)", re.I),
        re.compile(r"jobs\.ashbyhq\.com/[^/]+/([0-9a-f\-]{8,})", re.I),
    ]
    for pat in patterns:
        m = pat.search(url)
        if m:
            return m.group(1)
    return ""


def classify_is_internship(role_title: str, description: str = "", employment_type: str = "") -> bool:
    """Determine whether a listing is genuinely an internship/trainee/co-op rather than a full-time role."""
    title_low = (role_title or "").lower()
    emp_low = (employment_type or "").lower()
    desc_low = (description or "").lower()

    if any(k in title_low for k in INTERNSHIP_TITLE_KEYWORDS):
        # Even if title contains a keyword, guard against false positives like "Intern Program Manager"
        if "program manager" in title_low and "intern" in title_low and "internship" not in emp_low:
            return False
        if any(s in title_low for s in ("senior ", "staff ", "principal ", "director", "manager")):
            return False
        return True

    if any(k in emp_low for k in ("intern", "internship", "co-op", "apprentice", "trainee")):
        return True

    # If title does not identify it as an internship, reject senior/full-time postings that merely mention interns.
    if any(s in title_low for s in SENIOR_FULLTIME_KEYWORDS):
        return False
    if "full-time" in emp_low or "permanent" in emp_low:
        return False
    if re.search(r"\b(mentor(?:ing)?\s+interns|prior\s+internship\s+experience|from\s+intern\s+to)\b", desc_low):
        return False

    return bool(re.search(r"\b(summer\s+202\d\s+intern|co-op\s+student|currently\s+enrolled\s+student)\b", desc_low))


def _extract_degree_and_grad_years(text: str) -> tuple[List[str], List[str], str]:
    if not text:
        return [], [], "Not stated"
    degrees: List[str] = []
    for pat, label in (
        (r"\b(b\.?tech|b\.?e\.?|bachelor'?s|b\.?sc|bs\b|undergraduate)", "Bachelor's / Undergraduate"),
        (r"\b(m\.?tech|m\.?e\.?|master'?s|m\.?sc|ms\b|mba|postgraduate)", "Master's / Postgraduate"),
        (r"\b(ph\.?d|doctoral|doctorate)", "PhD / Doctorate"),
        (r"\b(computer science|cs\b|information technology|cybersecurity|data science|electrical engineering)", "CS / STEM"),
    ):
        if re.search(pat, text, re.IGNORECASE) and label not in degrees:
            degrees.append(label)

    grad_years = sorted(set(re.findall(r"\b(202[4-9]|203[0-2])\b", text)))
    elig_sentences = [
        s.strip()
        for s in re.split(r"(?<=[.!?])\s+", text)
        if any(k in s.lower() for k in ("eligib", "graduat", "pursuing", "enrolled", "degree", "citizen", "visa", "work authorization"))
    ]
    eligibility_summary = "; ".join(elig_sentences[:3])[:450] if elig_sentences else "Not stated"
    return degrees, grad_years, eligibility_summary


def _extract_domain_tags(text: str) -> List[str]:
    low = (text or "").lower()
    mapping = {
        "Artificial Intelligence": ("artificial intelligence", "generative ai", "llm", "ai agent"),
        "Machine Learning": ("machine learning", "deep learning", "pytorch", "tensorflow", "ml "),
        "Cybersecurity": ("cybersecurity", "security", "soc", "siem", "vulnerability", "threat"),
        "OSINT": ("osint", "open source intelligence", "threat intelligence"),
        "Software Development": ("software engineer", "backend", "full stack", "microservices", "apis"),
        "Data Science": ("data science", "data analyst", "analytics", "pandas", "sql"),
        "Fintech": ("fintech", "payments", "trading", "banking", "financial"),
        "Cloud Computing": ("cloud", "aws", "gcp", "azure", "kubernetes", "devops"),
        "Web Development": ("frontend", "react", "next.js", "web development", "typescript"),
        "Research": ("research intern", "student researcher", "publications", "paper"),
        "Product Management": ("product manager", "product management", "roadmap"),
    }
    tags = [dom for dom, kws in mapping.items() if any(kw in low for kw in kws)]
    return tags or ["Software Development"]


def _make_listing_id(company: str, role_title: str, source_url: str, ats_id: str) -> str:
    seed = f"{company.lower()}|{role_title.lower()}|{ats_id or source_url.lower()}"
    return f"int_{hashlib.sha256(seed.encode('utf-8')).hexdigest()[:14]}"


def _ensure_str_list(val: Any) -> List[str]:
    """Normalize list/string/scalar values into a clean list of non-empty strings."""
    if val is None:
        return []
    if isinstance(val, str):
        parts = [p.strip() for p in re.split(r"[,;\n]+", val) if p.strip()]
        return [p for p in parts if p.lower() not in {"not stated", "none", "n/a", "na"}]
    if isinstance(val, (list, tuple, set)):
        out: List[str] = []
        for item in val:
            s = str(item).strip()
            if s and s.lower() not in {"not stated", "none", "n/a", "na"}:
                out.append(s)
        return out
    s = str(val).strip()
    return [s] if s and s.lower() not in {"not stated", "none", "n/a", "na"} else []


_GENERIC_INVALID_TITLES = frozenset(
    {
        "not stated",
        "careers",
        "jobs",
        "open positions",
        "search results",
        "home",
        "page not found",
        "404",
        "access denied",
        "just a moment",
        "sign in",
        "login",
    }
)


def _is_valid_extracted_record(role_title: str, company: str) -> bool:
    """Reject malformed, placeholder, or error-page records while keeping valid listings with optional gaps."""
    title_low = (role_title or "").strip().lower()
    if not title_low or title_low in _GENERIC_INVALID_TITLES or len(title_low) < 3:
        return False
    if any(bad in title_low for bad in ("404 not found", "page not found", "access denied", "cloudflare")):
        return False
    if (company or "").strip().lower() in {"", "not stated"} and len(title_low) < 6:
        return False
    return True


class ExtractionEngine:
    """Transforms raw TinyAgent/TinySearch items into validated canonical InternshipListing models."""

    def __init__(self, llm_client: Optional[LLMClient] = None) -> None:
        self.llm_client = llm_client

    def extract_from_outcomes(
        self,
        outcomes: List[AgentVisitOutcome],
        *,
        search_mode: str,
        use_llm_enrichment: bool = True,
    ) -> List[InternshipListing]:
        now_iso = utc_now_iso()
        extracted: List[InternshipListing] = []

        for outcome in outcomes:
            cand = outcome.candidate
            if not outcome.ok or not outcome.extracted_items:
                continue

            for raw in outcome.extracted_items:
                if not isinstance(raw, dict):
                    continue
                role_title = normalize_role_title(
                    raw.get("role_title") or raw.get("title") or raw.get("job_title") or cand.title
                )
                raw_desc = (
                    raw.get("description_excerpt")
                    or raw.get("description")
                    or raw.get("job_description")
                    or cand.snippet
                    or ""
                )
                desc = sanitize_untrusted_text(str(raw_desc), max_chars=4000)
                emp_type = str(raw.get("employment_type") or "")

                company = normalize_company_name(raw.get("company") or raw.get("company_name") or cand.target_company)
                if company == "Not stated":
                    host = (urlparse(cand.url).hostname or "").replace("www.", "")
                    company = host.split(".")[0].title() if host else "Not stated"

                if not _is_valid_extracted_record(role_title, company):
                    continue

                if not classify_is_internship(role_title, desc, emp_type):
                    continue

                listing_url = str(raw.get("listing_url") or raw.get("url") or cand.url).strip()
                ok_url, norm_listing_url, _ = validate_external_url(listing_url)
                if not ok_url:
                    norm_listing_url = cand.url

                apply_url = str(raw.get("apply_url") or raw.get("application_url") or norm_listing_url).strip()
                ok_apply, norm_apply_url, _ = validate_external_url(apply_url)
                if not ok_apply:
                    norm_apply_url = norm_listing_url

                official_url = str(raw.get("official_company_url") or "").strip()
                all_urls = [norm_listing_url]
                if official_url:
                    ok_off, norm_off, _ = validate_external_url(official_url)
                    if ok_off and norm_off not in all_urls:
                        all_urls.append(norm_off)

                src_dom, src_type, src_rel = classify_source(norm_listing_url, company)
                ats_id = extract_ats_job_id(norm_listing_url) or extract_ats_job_id(norm_apply_url)

                location = normalize_location(raw.get("location"))
                work_mode = normalize_work_mode(raw.get("work_mode"), location, desc)
                duration = normalize_duration(raw.get("duration") or raw.get("internship_duration"))
                stipend = normalize_stipend(raw.get("stipend"))
                posting_date = normalize_posting_date(raw.get("posting_date"))
                deadline, deadline_type = normalize_deadline(raw.get("deadline") or raw.get("application_deadline"))

                req_skills = deduplicate_skills(
                    _ensure_str_list(raw.get("skills_required") or raw.get("required_skills") or raw.get("skills"))
                )
                pref_skills = deduplicate_skills(_ensure_str_list(raw.get("preferred_skills")))
                if not req_skills and desc:
                    req_skills = extract_skills_from_text(f"{role_title} {desc}")

                degrees = _ensure_str_list(raw.get("degree_requirements"))
                grad_years = _ensure_str_list(
                    raw.get("graduation_year_requirements") or raw.get("graduation_year")
                )
                eligibility = normalize_text(raw.get("eligibility"))
                responsibilities = _ensure_str_list(raw.get("responsibilities"))[:8]
                domain_tags = _extract_domain_tags(f"{role_title} {desc} {' '.join(req_skills)}")

                # Optional LLM enrichment on thin descriptions (never overrides explicit facts with guesses).
                if use_llm_enrichment and self.llm_client and self.llm_client.is_configured and len(desc) >= 80:
                    llm_res = self.llm_client.analyze_job_description(role_title=role_title, company=company, raw_text=desc)
                    if llm_res.ok and isinstance(llm_res.data, JobDescriptionAnalysisSchema):
                        parsed_jd = llm_res.data
                        if not parsed_jd.is_internship:
                            continue
                        if parsed_jd.skills_required:
                            req_skills = deduplicate_skills([*req_skills, *parsed_jd.skills_required])
                        if parsed_jd.preferred_skills:
                            pref_skills = deduplicate_skills([*pref_skills, *parsed_jd.preferred_skills])
                        if not degrees and parsed_jd.degree_requirements:
                            degrees = parsed_jd.degree_requirements
                        if not grad_years and parsed_jd.graduation_year_requirements:
                            grad_years = parsed_jd.graduation_year_requirements
                        if eligibility == "Not stated" and parsed_jd.eligibility_summary:
                            eligibility = normalize_text(parsed_jd.eligibility_summary)
                        if not responsibilities and parsed_jd.responsibilities:
                            responsibilities = parsed_jd.responsibilities[:8]
                        if parsed_jd.domain_tags:
                            domain_tags = parsed_jd.domain_tags

                # Deterministic fallback for degree/grad year/eligibility if still missing.
                if (not degrees or not grad_years or eligibility == "Not stated") and desc:
                    det_deg, det_yrs, det_elig = _extract_degree_and_grad_years(desc)
                    if not degrees:
                        degrees = det_deg
                    if not grad_years:
                        grad_years = det_yrs
                    if eligibility == "Not stated":
                        eligibility = det_elig

                is_open_flag = raw.get("is_open")
                status_txt = str(raw.get("status_text") or raw.get("application_status") or raw.get("status") or "").lower()
                if is_open_flag is False or any(k in status_txt for k in ("closed", "expired", "no longer accepting", "filled")):
                    verification_status = "Closed"
                    verified_at = now_iso
                elif is_open_flag is True and cand.source_type != "Official Career Page":
                    verification_status = "Open"
                    verified_at = now_iso
                else:
                    verification_status = "Unverified"
                    verified_at = ""

                confidence = 0.85 if src_type in ("Official Career Page", "Official ATS") else 0.72
                if not req_skills and len(desc) < 40:
                    confidence = min(confidence, 0.45)

                listing = InternshipListing(
                    id=_make_listing_id(company, role_title, norm_listing_url, ats_id),
                    company=company,
                    role_title=role_title,
                    search_mode=search_mode,
                    source_type=src_type,
                    source_domain=src_dom,
                    source_url=norm_listing_url,
                    location=location,
                    work_mode=work_mode,
                    duration=duration,
                    stipend=stipend,
                    eligibility=eligibility,
                    degree_requirements=degrees,
                    graduation_year_requirements=grad_years,
                    skills_required=req_skills,
                    preferred_skills=pref_skills,
                    responsibilities=responsibilities,
                    posting_date=posting_date,
                    deadline=deadline,
                    deadline_type=deadline_type,
                    apply_url=norm_apply_url,
                    preferred_source=all_urls[-1] if official_url and all_urls else norm_listing_url,
                    all_source_urls=all_urls,
                    retrieved_at=now_iso,
                    last_verified_at=verified_at,
                    verification_status=verification_status,
                    confidence=confidence,
                    domain_tags=domain_tags,
                    description_excerpt=desc,
                    source_reliability=src_rel,
                    ats_job_id=ats_id,
                    employment_type="Internship",
                )
                extracted.append(listing)

        return extracted
