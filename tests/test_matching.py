"""Tests for eligibility independence, match score calculation, and profile-distinct rankings."""

from core.eligibility_checker import check_eligibility
from core.matching_engine import MatchingEngine
from core.profile_parser import normalize_profile
from core.ranking_engine import rank_internships
from database.models import InternshipListing


def test_eligibility_independent_of_high_skill_match():
    student = normalize_profile(
        {
            "degree": "B.Tech Computer Science",
            "graduation_year": 2028,
            "skills": ["Python", "PyTorch", "Docker", "Kubernetes"],
            "preferred_roles": ["ML Intern"],
            "preferred_domains": ["Machine Learning"],
        }
    )
    listing = InternshipListing(
        id="int_phd",
        company="DeepLab",
        role_title="ML Research Intern",
        skills_required=["Python", "PyTorch", "Docker"],
        degree_requirements=["PhD / Doctorate"],
        graduation_year_requirements=["2025", "2026"],
        eligibility="Must be a PhD candidate graduating in 2025 or 2026.",
        domain_tags=["Machine Learning"],
        verification_status="Open",
    )

    elig = check_eligibility(student, listing)
    assert elig.status == "Not eligible"

    scored = MatchingEngine().score_listing(student, listing)
    assert scored.eligibility_status == "Not eligible"
    assert scored.matched_skills == ["Python", "PyTorch", "Docker"]


def test_missing_eligibility_not_penalized_as_failure():
    student = normalize_profile(
        {
            "degree": "B.Tech IT",
            "graduation_year": 2027,
            "skills": ["Python"],
            "preferred_roles": ["Software Intern"],
        }
    )
    listing = InternshipListing(id="int_unclear", company="StartupX", role_title="Software Intern", skills_required=["Python"])
    elig = check_eligibility(student, listing)
    assert elig.status == "Eligibility unclear"


def test_materially_different_profiles_produce_different_rankings():
    cyber_student = normalize_profile(
        {
            "id": "p_cyber",
            "degree": "B.Tech Cybersecurity",
            "graduation_year": 2027,
            "skills": ["Python", "Linux", "Wireshark", "SIEM"],
            "preferred_roles": ["Security Intern"],
            "preferred_domains": ["Cybersecurity", "OSINT"],
        }
    )
    web_student = normalize_profile(
        {
            "id": "p_web",
            "degree": "B.Tech CS",
            "graduation_year": 2027,
            "skills": ["React", "TypeScript", "Next.js", "Node.js"],
            "preferred_roles": ["Frontend Web Intern"],
            "preferred_domains": ["Web Development"],
        }
    )

    sec_job = InternshipListing(
        id="j_sec",
        company="SentinelSec",
        role_title="Cybersecurity & SOC Intern",
        skills_required=["Python", "Linux", "SIEM", "Wireshark"],
        domain_tags=["Cybersecurity"],
        verification_status="Open",
    )
    web_job = InternshipListing(
        id="j_web",
        company="PixelForge",
        role_title="Frontend Web Development Intern",
        skills_required=["React", "TypeScript", "Next.js"],
        domain_tags=["Web Development"],
        verification_status="Open",
    )

    engine = MatchingEngine()
    cyber_ranked = rank_internships(
        engine.score_all(cyber_student, [sec_job.model_copy(), web_job.model_copy()]),
        profile=cyber_student,
    )
    web_ranked = rank_internships(
        engine.score_all(web_student, [sec_job.model_copy(), web_job.model_copy()]),
        profile=web_student,
    )

    assert cyber_ranked[0].id == "j_sec"
    assert web_ranked[0].id == "j_web"
    assert cyber_ranked[0].match_score > cyber_ranked[1].match_score
    assert web_ranked[0].match_score > web_ranked[1].match_score
