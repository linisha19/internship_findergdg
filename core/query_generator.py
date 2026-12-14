"""Search query generator for Mode A (Discover), Mode B (Target Companies), and Mode C (Hybrid)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional
from urllib.parse import urlparse

from database.models import StudentProfile
from utils.security import validate_external_url


@dataclass
class SearchQuerySpec:
    query: str
    purpose: str
    mode_tag: str  # discover | target
    target_company: str = ""
    target_url: str = ""
    include_domains: Optional[str] = None
    location: Optional[str] = None


def parse_company_or_url(entry: str) -> tuple[str, str]:
    """Split a target input into (company_name, optional_career_url)."""
    text = (entry or "").strip()
    if not text:
        return "", ""
    if "://" in text or ("." in text and " " not in text and "/" in text) or text.startswith(("www.", "careers.", "jobs.")):
        ok, norm_url, _ = validate_external_url(text)
        if ok:
            host = (urlparse(norm_url).hostname or "").lower()
            parts = [p for p in host.split(".") if p not in {"www", "careers", "jobs", "boards", "apply", "com", "org", "io", "ai", "co", "uk", "in"}]
            company = parts[0].title() if parts else host
            return company, norm_url
    return text, ""


def generate_discovery_queries(
    profile: StudentProfile,
    *,
    search_mode: Optional[str] = None,
    target_companies_input: Optional[List[str]] = None,
    max_queries: int = 6,
) -> List[SearchQuerySpec]:
    """Generate structured TinySearch and TinyAgent query specifications from student profile."""
    mode = (search_mode or profile.search_mode or "hybrid").lower()
    roles = profile.preferred_roles[:3] or ["Software Engineering Intern"]
    domains = profile.preferred_domains[:2]
    skills = profile.skills[:4]
    loc = profile.preferred_locations[0] if profile.preferred_locations else ""
    work_mode = "" if profile.work_mode in ("Any", "") else profile.work_mode
    grad_year_hint = str(profile.graduation_year) if profile.graduation_year else ""

    raw_targets = target_companies_input if target_companies_input is not None else profile.preferred_companies
    target_specs: List[SearchQuerySpec] = []
    discover_specs: List[SearchQuerySpec] = []

    # Mode B or Target leg of Mode C: Target Companies
    if mode in ("target", "hybrid") and raw_targets:
        for entry in raw_targets[:5]:
            company_name, career_url = parse_company_or_url(entry)
            if not company_name and not career_url:
                continue
            role_phrase = roles[0]
            q_parts = [company_name or career_url, role_phrase, "internship"]
            if loc:
                q_parts.append(loc)
            target_specs.append(
                SearchQuerySpec(
                    query=" ".join(p for p in q_parts if p),
                    purpose=f"Find live internship openings at target company {company_name or career_url}",
                    mode_tag="target",
                    target_company=company_name,
                    target_url=career_url,
                    location=loc or None,
                )
            )
            if career_url and len(target_specs) < max_queries:
                host = urlparse(career_url).hostname or ""
                target_specs.append(
                    SearchQuerySpec(
                        query=f"site:{host} intern OR internship {' '.join(domains[:1])}".strip(),
                        purpose=f"Discover internship postings on {host}",
                        mode_tag="target",
                        target_company=company_name,
                        target_url=career_url,
                        include_domains=host or None,
                        location=loc or None,
                    )
                )

    # Mode A or Discovery leg of Mode C: Broad Live Discovery
    if mode in ("discover", "hybrid"):
        for role in roles[:2]:
            domain_kw = domains[0] if domains else ""
            skill_kw = " ".join(skills[:2])
            q = f"{role} internship {domain_kw} {skill_kw} {work_mode} {loc}".strip()
            q = " ".join(q.split())
            discover_specs.append(
                SearchQuerySpec(
                    query=q,
                    purpose=f"Discover open {role} internships matching student skills and domain",
                    mode_tag="discover",
                    location=loc or None,
                )
            )

        # ATS-focused discovery across Greenhouse, Lever, SmartRecruiters, Workday, Wellfound
        ats_domains = "boards.greenhouse.io,job-boards.greenhouse.io,jobs.lever.co,jobs.smartrecruiters.com"
        primary_role = roles[0]
        ats_q = f"{primary_role} intern {domains[0] if domains else ''} {skills[0] if skills else ''} {grad_year_hint}".strip()
        discover_specs.append(
            SearchQuerySpec(
                query=" ".join(ats_q.split()),
                purpose="Discover official ATS internship listings on Greenhouse, Lever, and SmartRecruiters",
                mode_tag="discover",
                include_domains=ats_domains,
                location=loc or None,
            )
        )

        # Job-board / regional discovery (Internshala, Wellfound, LinkedIn public)
        board_q = f"{primary_role} internship {loc or 'remote'} apply".strip()
        discover_specs.append(
            SearchQuerySpec(
                query=" ".join(board_q.split()),
                purpose="Discover public internship listings across job boards and company portals",
                mode_tag="discover",
                include_domains="internshala.com,wellfound.com,linkedin.com",
                location=loc or None,
            )
        )

    if mode == "hybrid" and target_specs and discover_specs and max_queries >= 2:
        target_cap = max(1, max_queries // 2)
        specs = [*target_specs[:target_cap], *discover_specs]
    else:
        specs = [*target_specs, *discover_specs]

    # Deduplicate by query text while respecting max_queries
    seen = set()
    unique: List[SearchQuerySpec] = []
    for sp in specs:
        key = (sp.query.lower(), sp.target_url.lower(), sp.include_domains or "")
        if key not in seen:
            seen.add(key)
            unique.append(sp)
        if len(unique) >= max_queries:
            break
    return unique
