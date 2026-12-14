"""Transparent, configurable 0-100 matching engine combining deterministic scoring and optional LLM rationale."""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

from config import DEFAULT_SCORING_WEIGHTS
from core.eligibility_checker import check_eligibility
from core.llm_client import LLMClient, MatchExplanationSchema
from core.normalizer import parse_duration_months, parse_stipend_monthly_value
from core.profile_parser import summarize_profile_for_llm
from core.skill_extractor import canonicalize_skill, deduplicate_skills, extract_skills_from_text
from database.models import InternshipListing, ResumeAnalysisResult, StudentProfile


def _tokenize(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(t) > 1}


def _skill_evidence_weight(skill_canon: str, resume_analysis: Optional[ResumeAnalysisResult]) -> float:
    """Weight a matched skill based on resume proof if available (demonstrated > listed)."""
    if not resume_analysis or not resume_analysis.classified_skills:
        return 1.0
    for cs in resume_analysis.classified_skills:
        if canonicalize_skill(cs.skill).lower() == skill_canon.lower():
            if cs.evidence_status == "demonstrated":
                return 1.0
            if cs.evidence_status == "partially_demonstrated":
                return 0.8
            if cs.evidence_status == "listed_without_evidence":
                return 0.65
    return 0.85


def _score_technical_skills(
    profile: StudentProfile,
    listing: InternshipListing,
    resume_analysis: Optional[ResumeAnalysisResult],
) -> Tuple[float, List[str], List[str], List[str]]:
    """Return (ratio 0..1, matched_skills, partially_matched_skills, missing_skills)."""
    student_skills = deduplicate_skills(profile.skills)
    if resume_analysis and resume_analysis.confirmed_by_user:
        student_skills = deduplicate_skills(
            [
                *student_skills,
                *resume_analysis.technical_skills,
                *resume_analysis.programming_languages,
                *resume_analysis.frameworks,
                *resume_analysis.tools,
            ]
        )

    student_map = {s.lower(): s for s in student_skills}
    req_skills = deduplicate_skills(listing.skills_required)
    pref_skills = deduplicate_skills(listing.preferred_skills)

    # If listing didn't separate skills, extract from description excerpt.
    if not req_skills and listing.description_excerpt:
        req_skills = extract_skills_from_text(f"{listing.role_title} {listing.description_excerpt}")

    if not req_skills and not pref_skills:
        # Neutral non-punitive score when job description omits explicit skill tags.
        return 0.55, [], [], []

    matched: List[str] = []
    partial: List[str] = []
    missing: List[str] = []

    req_score_sum = 0.0
    for sk in req_skills:
        key = sk.lower()
        if key in student_map:
            ev_w = _skill_evidence_weight(sk, resume_analysis)
            if ev_w >= 0.85:
                matched.append(sk)
            else:
                partial.append(sk)
            req_score_sum += ev_w
        else:
            # Check partial token overlap (e.g. "Network Security" vs "Cybersecurity")
            sk_toks = _tokenize(sk)
            if any(sk_toks & _tokenize(st) for st in student_skills) and len(sk_toks) > 1:
                partial.append(sk)
                req_score_sum += 0.45
            else:
                missing.append(sk)

    pref_score_sum = 0.0
    for sk in pref_skills:
        key = sk.lower()
        if key in student_map:
            if sk not in matched:
                matched.append(sk)
            pref_score_sum += _skill_evidence_weight(sk, resume_analysis)
        elif sk not in missing and sk not in partial:
            missing.append(sk)

    req_ratio = (req_score_sum / len(req_skills)) if req_skills else 0.65
    pref_ratio = (pref_score_sum / len(pref_skills)) if pref_skills else req_ratio
    combined_ratio = min(1.0, (0.8 * req_ratio + 0.2 * pref_ratio) if pref_skills else req_ratio)
    return combined_ratio, matched, partial, missing


def _score_role_relevance(profile: StudentProfile, listing: InternshipListing) -> float:
    if not profile.preferred_roles:
        return 0.6
    role_tokens = _tokenize(listing.role_title) | _tokenize(" ".join(listing.responsibilities[:3]))
    if not role_tokens:
        return 0.5
    best = 0.0
    title_low = listing.role_title.lower()
    for pref in profile.preferred_roles:
        pref_low = pref.lower().strip()
        if pref_low in title_low or title_low in pref_low:
            best = max(best, 1.0)
            continue
        p_toks = _tokenize(pref_low) - {"intern", "internship", "trainee"}
        r_toks = _tokenize(listing.role_title) - {"intern", "internship", "trainee"}
        if p_toks and r_toks:
            overlap = len(p_toks & r_toks) / len(p_toks | r_toks)
            best = max(best, min(1.0, overlap * 1.4))
    return max(0.1, best)


def _score_experience_projects(profile: StudentProfile, listing: InternshipListing) -> float:
    text_blob = " ".join([*profile.academic_projects, *profile.certifications, profile.additional_experience]).strip()
    if not text_blob:
        return 0.4  # Neutral when optional projects/experience are not yet entered
    exp_tokens = _tokenize(text_blob)
    jd_tokens = _tokenize(
        " ".join([listing.role_title, listing.description_excerpt, *listing.skills_required, *listing.responsibilities])
    )
    if not jd_tokens:
        return 0.6
    overlap = len(exp_tokens & jd_tokens)
    return min(1.0, 0.35 + (overlap / max(4, min(12, len(jd_tokens)))) * 0.65)


def _score_domain_preference(profile: StudentProfile, listing: InternshipListing) -> float:
    if not profile.preferred_domains:
        return 0.6
    p_doms = {d.lower() for d in profile.preferred_domains}
    l_doms = {d.lower() for d in listing.domain_tags}
    if not l_doms:
        return 0.5
    if p_doms & l_doms:
        return 1.0
    # Soft check against role title/description
    combined = f"{listing.role_title} {listing.description_excerpt}".lower()
    if any(d in combined for d in p_doms):
        return 0.85
    return 0.15


def _score_location_work_mode(profile: StudentProfile, listing: InternshipListing) -> float:
    score = 0.0
    # Work mode (50% of this bucket)
    if profile.work_mode in ("Any", "", "Not stated") or listing.work_mode == "Not stated":
        score += 0.35
    elif profile.work_mode.lower() == listing.work_mode.lower():
        score += 0.5
    elif listing.work_mode == "Remote":
        score += 0.45
    else:
        score += 0.1

    # Location (50% of this bucket)
    if not profile.preferred_locations or listing.location == "Not stated" or listing.work_mode == "Remote":
        score += 0.4
    else:
        loc_low = listing.location.lower()
        if any(pl.lower() in loc_low or loc_low in pl.lower() for pl in profile.preferred_locations):
            score += 0.5
        else:
            score += 0.1
    return min(1.0, score)


def _score_duration(profile: StudentProfile, listing: InternshipListing) -> float:
    if not profile.min_duration_months:
        return 0.7
    months = parse_duration_months(listing.duration)
    if months is None:
        return 0.65  # Do not penalize missing duration as failure
    return 1.0 if months >= profile.min_duration_months else max(0.2, months / profile.min_duration_months)


def _score_stipend(profile: StudentProfile, listing: InternshipListing) -> float:
    if not profile.min_stipend:
        return 0.7
    val = parse_stipend_monthly_value(listing.stipend)
    if val is None:
        return 0.65  # Do not penalize unstated stipend as failure
    if val >= profile.min_stipend:
        return 1.0
    if val == 0:
        return 0.1
    return max(0.2, val / profile.min_stipend)


def _build_deterministic_rationale(
    listing: InternshipListing,
    matched: List[str],
    partial: List[str],
    missing: List[str],
    elig_reasons: List[str],
    domain_ratio: float,
    role_ratio: float,
) -> str:
    bullets: List[str] = []
    if matched:
        bullets.append(f"Strong alignment on {', '.join(matched[:5])}.")
    elif partial:
        bullets.append(f"Partial alignment on {', '.join(partial[:4])}.")
    else:
        bullets.append("Limited direct overlap with listed required skills.")

    if role_ratio >= 0.75:
        bullets.append(f"Role '{listing.role_title}' closely matches your target role preferences.")
    if domain_ratio >= 0.85 and listing.domain_tags:
        bullets.append(f"Domain compatibility: {', '.join(listing.domain_tags[:3])}.")
    if elig_reasons:
        bullets.append(elig_reasons[0])
    if missing:
        bullets.append(f"Missing skills to bridge: {', '.join(missing[:4])}.")
    return " ".join(bullets)


class MatchingEngine:
    """Computes transparent 0-100 match scores with configurable weights and explanations."""

    def __init__(
        self,
        *,
        weights: Optional[Dict[str, int]] = None,
        llm_client: Optional[LLMClient] = None,
    ) -> None:
        self.weights = self._normalize_weights(weights or DEFAULT_SCORING_WEIGHTS)
        self.llm_client = llm_client

    @staticmethod
    def _normalize_weights(raw: Dict[str, int]) -> Dict[str, float]:
        merged = {k: max(0.0, float(raw.get(k, v))) for k, v in DEFAULT_SCORING_WEIGHTS.items()}
        total = sum(merged.values())
        if total <= 0:
            return {k: float(v) for k, v in DEFAULT_SCORING_WEIGHTS.items()}
        return {k: (v / total) * 100.0 for k, v in merged.items()}

    def score_listing(
        self,
        profile: StudentProfile,
        listing: InternshipListing,
        *,
        resume_analysis: Optional[ResumeAnalysisResult] = None,
        use_llm_explanation: bool = False,
    ) -> InternshipListing:
        elig = check_eligibility(profile, listing)
        tech_ratio, matched, partial, missing = _score_technical_skills(profile, listing, resume_analysis)
        role_ratio = _score_role_relevance(profile, listing)
        exp_ratio = _score_experience_projects(profile, listing)
        dom_ratio = _score_domain_preference(profile, listing)
        loc_ratio = _score_location_work_mode(profile, listing)
        dur_ratio = _score_duration(profile, listing)
        stip_ratio = _score_stipend(profile, listing)

        breakdown = {
            "technical_skills": round(tech_ratio * self.weights["technical_skills"], 1),
            "role_relevance": round(role_ratio * self.weights["role_relevance"], 1),
            "educational_eligibility": round(elig.education_fit_ratio * self.weights["educational_eligibility"], 1),
            "experience_projects": round(exp_ratio * self.weights["experience_projects"], 1),
            "domain_preference": round(dom_ratio * self.weights["domain_preference"], 1),
            "location_work_mode": round(loc_ratio * self.weights["location_work_mode"], 1),
            "duration_preference": round(dur_ratio * self.weights["duration_preference"], 1),
            "stipend_preference": round(stip_ratio * self.weights["stipend_preference"], 1),
        }
        total_score = int(round(min(100.0, max(0.0, sum(breakdown.values())))))

        rationale = _build_deterministic_rationale(
            listing, matched, partial, missing, elig.reasons, dom_ratio, role_ratio
        )

        if use_llm_explanation and self.llm_client and self.llm_client.is_configured:
            student_sum = summarize_profile_for_llm(profile)
            intern_sum = (
                f"Company: {listing.company}\nRole: {listing.role_title}\n"
                f"Required Skills: {', '.join(listing.skills_required)}\n"
                f"Preferred Skills: {', '.join(listing.preferred_skills)}\n"
                f"Eligibility: {listing.eligibility}\n"
                f"Description: {listing.description_excerpt[:1000]}"
            )
            llm_res = self.llm_client.explain_match(student_summary=student_sum, internship_summary=intern_sum)
            if llm_res.ok and isinstance(llm_res.data, MatchExplanationSchema) and llm_res.data.match_rationale:
                rationale = llm_res.data.match_rationale

        listing.match_score = total_score
        listing.matched_skills = matched
        listing.partially_matched_skills = partial
        listing.missing_skills = missing
        listing.eligibility_status = elig.status
        listing.eligibility_reasons = elig.reasons
        listing.match_rationale = rationale
        listing.score_breakdown = breakdown
        return listing

    def score_all(
        self,
        profile: StudentProfile,
        listings: List[InternshipListing],
        *,
        resume_analysis: Optional[ResumeAnalysisResult] = None,
        use_llm_for_top_n: int = 0,
    ) -> List[InternshipListing]:
        # First pass deterministic scoring across all listings.
        scored = [
            self.score_listing(profile, item, resume_analysis=resume_analysis, use_llm_explanation=False)
            for item in listings
        ]
        # Optionally enrich top N matches with LLM semantic explanations.
        if use_llm_for_top_n > 0 and self.llm_client and self.llm_client.is_configured:
            scored.sort(key=lambda x: x.match_score, reverse=True)
            for idx in range(min(use_llm_for_top_n, len(scored))):
                self.score_listing(profile, scored[idx], resume_analysis=resume_analysis, use_llm_explanation=True)
        return scored
