"""Comprehensive Resume Gap Analysis across single and top-ranked live internships."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from typing import Any, Dict, List, Optional

from core.internship_readiness import calculate_internship_readiness
from core.profile_parser import compute_profile_fingerprint
from core.skill_extractor import canonicalize_skill, deduplicate_skills, extract_skills_from_text, get_skill_category
from database.models import InternshipListing, ResumeAnalysisResult, StudentProfile
from utils.date_utils import utc_now_iso


def compute_gap_fingerprint(
    profile: StudentProfile,
    listings: List[InternshipListing],
    resume_analysis: Optional[ResumeAnalysisResult] = None,
) -> str:
    """Compute cache invalidation fingerprint across profile, resume, domain, and internship descriptions."""
    payload = {
        "profile_fp": compute_profile_fingerprint(profile),
        "resume_hash": resume_analysis.file_hash if resume_analysis else "",
        "resume_confirmed": resume_analysis.confirmed_by_user if resume_analysis else False,
        "resume_skills": sorted(s.lower() for s in (resume_analysis.technical_skills if resume_analysis else [])),
        "classified": [
            (cs.skill.lower(), cs.evidence_status)
            for cs in (resume_analysis.classified_skills if resume_analysis else [])
        ],
        "listings": [
            (x.id, sorted(x.skills_required), sorted(x.preferred_skills), x.match_score)
            for x in listings[:25]
        ],
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def analyze_single_internship_gap(
    profile: StudentProfile,
    listing: InternshipListing,
    resume_analysis: Optional[ResumeAnalysisResult] = None,
) -> Dict[str, Any]:
    """Compare confirmed resume profile against one specific discovered internship."""
    readiness = calculate_internship_readiness(profile, listing, resume_analysis)
    evidence_lookup: Dict[str, str] = {s.lower(): "listed_without_evidence" for s in deduplicate_skills(profile.skills)}
    if resume_analysis:
        for cs in resume_analysis.classified_skills:
            evidence_lookup[canonicalize_skill(cs.skill).lower()] = cs.evidence_status

    req = deduplicate_skills(listing.skills_required)
    if not req and listing.description_excerpt:
        req = extract_skills_from_text(f"{listing.role_title} {listing.description_excerpt}")
    pref = deduplicate_skills(listing.preferred_skills)

    demonstrated: List[str] = []
    listed_no_proof: List[str] = []
    partial: List[str] = []
    missing_req: List[str] = []
    missing_pref: List[str] = []
    missing_tools: List[str] = []
    missing_domains: List[str] = []

    for is_required, skill_group in ((True, req), (False, pref)):
        for sk in skill_group:
            st = evidence_lookup.get(sk.lower(), "not_found")
            if st == "demonstrated":
                if sk not in demonstrated:
                    demonstrated.append(sk)
            elif st == "partially_demonstrated":
                if sk not in partial:
                    partial.append(sk)
            elif st == "listed_without_evidence":
                if sk not in listed_no_proof:
                    listed_no_proof.append(sk)
            else:
                if is_required:
                    if sk not in missing_req:
                        missing_req.append(sk)
                elif sk not in missing_req and sk not in missing_pref:
                    missing_pref.append(sk)
                cat = get_skill_category(sk)
                if cat == "Tool" and sk not in missing_tools:
                    missing_tools.append(sk)
                elif cat == "Domain" and sk not in missing_domains:
                    missing_domains.append(sk)

    return {
        "internship_id": listing.id,
        "company": listing.company,
        "role_title": listing.role_title,
        "readiness": readiness.to_dict(),
        "skills_demonstrated": demonstrated,
        "skills_listed_without_evidence": listed_no_proof,
        "partially_demonstrated_skills": partial,
        "missing_required_skills": missing_req,
        "missing_preferred_skills": missing_pref,
        "missing_tools": missing_tools,
        "missing_domain_knowledge": missing_domains,
    }


def analyze_overall_skill_gaps(
    profile: StudentProfile,
    listings: List[InternshipListing],
    resume_analysis: Optional[ResumeAnalysisResult] = None,
    *,
    top_n: int = 15,
) -> Dict[str, Any]:
    """Aggregate skill gaps, priorities (HIGH/MEDIUM/LOW), readiness scores, and opportunity unlocks."""
    analysed_listings = listings[:top_n]
    fingerprint = compute_gap_fingerprint(profile, analysed_listings, resume_analysis)

    evidence_lookup: Dict[str, str] = {s.lower(): "listed_without_evidence" for s in deduplicate_skills(profile.skills)}
    if resume_analysis:
        for sk in deduplicate_skills(
            [*resume_analysis.technical_skills, *resume_analysis.programming_languages, *resume_analysis.frameworks, *resume_analysis.tools]
        ):
            evidence_lookup.setdefault(sk.lower(), "listed_without_evidence")
        for cs in resume_analysis.classified_skills:
            evidence_lookup[canonicalize_skill(cs.skill).lower()] = cs.evidence_status

    possessed = sorted(
        {canonicalize_skill(k) for k, v in evidence_lookup.items() if v == "demonstrated"}
    )
    to_improve = sorted(
        {canonicalize_skill(k) for k, v in evidence_lookup.items() if v in ("partially_demonstrated", "listed_without_evidence")}
    )

    total_freq: Counter[str] = Counter()
    mandatory_freq: Counter[str] = Counter()
    preferred_freq: Counter[str] = Counter()
    top_match_freq: Counter[str] = Counter()
    skill_to_internships: Dict[str, List[str]] = {}
    readiness_summaries: List[Dict[str, Any]] = []

    domain_keywords = " ".join(profile.preferred_domains).lower()

    for idx, item in enumerate(analysed_listings):
        readiness = calculate_internship_readiness(profile, item, resume_analysis)
        readiness_summaries.append(readiness.to_dict())

        req = deduplicate_skills(item.skills_required)
        if not req and item.description_excerpt:
            req = extract_skills_from_text(f"{item.role_title} {item.description_excerpt}")
        pref = deduplicate_skills(item.preferred_skills)

        label = f"{item.company} - {item.role_title}"
        seen_in_item = set()

        for sk in req:
            total_freq[sk] += 1
            mandatory_freq[sk] += 1
            if idx < 5 or item.match_score >= 70:
                top_match_freq[sk] += 1
            if sk not in seen_in_item:
                skill_to_internships.setdefault(sk, []).append(label)
                seen_in_item.add(sk)

        for sk in pref:
            if sk not in req:
                total_freq[sk] += 1
            preferred_freq[sk] += 1
            if sk not in seen_in_item:
                skill_to_internships.setdefault(sk, []).append(label)
                seen_in_item.add(sk)

    prioritised_gaps: List[Dict[str, Any]] = []
    high_missing: List[str] = []
    med_missing: List[str] = []
    low_missing: List[str] = []

    for sk, freq in total_freq.most_common():
        ev_status = evidence_lookup.get(sk.lower(), "not_found")
        if ev_status == "demonstrated":
            continue

        mand_cnt = mandatory_freq.get(sk, 0)
        pref_cnt = preferred_freq.get(sk, 0)
        top_cnt = top_match_freq.get(sk, 0)
        cat = get_skill_category(sk)
        domain_bonus = 1.5 if (domain_keywords and (sk.lower() in domain_keywords or cat.lower() in domain_keywords)) else 0.0

        priority_score = (mand_cnt * 3.0) + (pref_cnt * 1.2) + (top_cnt * 1.5) + domain_bonus

        if ev_status == "not_found":
            if mand_cnt >= 2 or (mand_cnt >= 1 and top_cnt >= 1) or priority_score >= 5.0:
                priority = "HIGH"
                high_missing.append(sk)
            elif mand_cnt == 1 or pref_cnt >= 2 or priority_score >= 2.5:
                priority = "MEDIUM"
                med_missing.append(sk)
            else:
                priority = "LOW"
                low_missing.append(sk)
        else:
            # Partially demonstrated or listed without proof -> needs portfolio reinforcement
            priority = "MEDIUM" if mand_cnt >= 1 else "LOW"

        prioritised_gaps.append(
            {
                "skill": sk,
                "category": cat,
                "priority": priority,
                "priority_score": round(priority_score, 2),
                "frequency": freq,
                "mandatory_count": mand_cnt,
                "preferred_count": pref_cnt,
                "top_match_count": top_cnt,
                "opportunities_unlocked": len(skill_to_internships.get(sk, [])),
                "relevant_internships": skill_to_internships.get(sk, [])[:5],
                "current_evidence": ev_status,
            }
        )

    prioritised_gaps.sort(
        key=lambda g: (
            {"HIGH": 0, "MEDIUM": 1, "LOW": 2}.get(g["priority"], 3),
            -g["priority_score"],
            -g["frequency"],
        )
    )

    most_requested = [
        {
            "skill": sk,
            "total_requests": cnt,
            "mandatory": mandatory_freq.get(sk, 0),
            "preferred": preferred_freq.get(sk, 0),
            "student_status": evidence_lookup.get(sk.lower(), "not_found"),
        }
        for sk, cnt in total_freq.most_common(15)
    ]

    unlock_skills = [
        {
            "skill": g["skill"],
            "opportunities_unlocked": g["opportunities_unlocked"],
            "priority": g["priority"],
        }
        for g in prioritised_gaps
        if g["current_evidence"] == "not_found"
    ][:8]

    return {
        "fingerprint": fingerprint,
        "generated_at": utc_now_iso(),
        "internships_analysed": len(analysed_listings),
        "possessed_skills": possessed,
        "skills_to_improve": to_improve,
        "high_priority_missing": high_missing,
        "medium_priority_missing": med_missing,
        "low_priority_missing": low_missing,
        "most_requested_skills": most_requested,
        "high_match_requested_skills": [sk for sk, _ in top_match_freq.most_common(10)],
        "unlock_skills": unlock_skills,
        "prioritised_gaps": prioritised_gaps,
        "readiness_summaries": readiness_summaries,
    }
