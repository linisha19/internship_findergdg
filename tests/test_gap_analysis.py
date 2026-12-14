"""Tests for Resume Gap Analysis, Readiness Scoring, Learning Roadmap, and continuous updates."""

from core.gap_analysis import analyze_overall_skill_gaps, analyze_single_internship_gap, compute_gap_fingerprint
from core.internship_readiness import calculate_internship_readiness
from core.learning_roadmap import LearningRoadmapGenerator
from core.profile_parser import normalize_profile
from database.models import ClassifiedSkill, InternshipListing, ResumeAnalysisResult


def test_gap_analysis_readiness_roadmap_and_invalidation():
    profile = normalize_profile(
        {
            "id": "p_gap",
            "degree": "B.Tech Computer Science",
            "graduation_year": 2027,
            "skills": ["Python", "Linux", "Docker"],
            "preferred_roles": ["Cybersecurity Intern"],
            "preferred_domains": ["Cybersecurity"],
        }
    )
    resume = ResumeAnalysisResult(
        id="res_1",
        profile_id="p_gap",
        filename="cv.pdf",
        file_hash="hash_v1",
        technical_skills=["Python", "Linux", "Docker"],
        classified_skills=[
            ClassifiedSkill(skill="Python", category="Programming Language", evidence_status="demonstrated"),
            ClassifiedSkill(skill="Linux", category="Tool", evidence_status="partially_demonstrated"),
            ClassifiedSkill(skill="Docker", category="Tool", evidence_status="listed_without_evidence"),
        ],
        confirmed_by_user=True,
    )
    listings = [
        InternshipListing(
            id="int_a",
            company="CloudSec",
            role_title="Security Intern",
            skills_required=["Python", "Linux", "SIEM"],
            preferred_skills=["Threat Intelligence", "Docker"],
            degree_requirements=["Bachelor's"],
            graduation_year_requirements=["2027"],
            match_score=82,
        ),
        InternshipListing(
            id="int_b",
            company="NetGuard",
            role_title="SOC Analyst Intern",
            skills_required=["SIEM", "Wireshark", "Python"],
            preferred_skills=["Kubernetes"],
            match_score=74,
        ),
    ]

    # Single readiness & gap
    rd = calculate_internship_readiness(profile, listings[0], resume)
    assert 0 <= rd.readiness_score <= 100
    assert "SIEM" in rd.missing_mandatory_skills
    assert rd.eligibility_status == "Eligible"
    assert "not hiring probability" in rd.calculation_explanation.lower()

    single = analyze_single_internship_gap(profile, listings[0], resume)
    assert "Python" in single["skills_demonstrated"]
    assert "Docker" in single["skills_listed_without_evidence"]

    # Overall gap + priorities
    overall = analyze_overall_skill_gaps(profile, listings, resume)
    assert "SIEM" in overall["high_priority_missing"]
    assert len(overall["readiness_summaries"]) == 2

    # Roadmap generation (deterministic fallback)
    roadmap = LearningRoadmapGenerator(llm_client=None).generate(profile=profile, gap_report=overall)
    assert len(roadmap["items"]) >= 1
    siem_item = next(i for i in roadmap["items"] if i["skill"] == "SIEM")
    assert siem_item["priority"] == "HIGH"
    assert siem_item["estimated_duration"].startswith("Estimate:")
    assert siem_item["suggested_project"]

    # Fingerprint invalidates when skills or resume change
    fp1 = compute_gap_fingerprint(profile, listings, resume)
    profile.skills.append("SIEM")
    fp2 = compute_gap_fingerprint(profile, listings, resume)
    assert fp1 != fp2
