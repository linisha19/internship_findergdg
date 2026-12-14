"""Tests for student profile normalization, validation, and comparison."""

from core.profile_parser import compare_profiles, normalize_profile, validate_profile


def test_profile_validation_rejects_missing_required_fields():
    prof = normalize_profile({"degree": "", "skills": [], "preferred_roles": [], "graduation_year": 1990})
    ok, errors = validate_profile(prof)
    assert ok is False
    assert any("skill" in e.lower() for e in errors)
    assert any("role" in e.lower() for e in errors)
    assert any("degree" in e.lower() for e in errors)
    assert any("graduation year" in e.lower() for e in errors)


def test_profile_deduplicates_skills_and_compares_profiles():
    p1 = normalize_profile(
        {
            "profile_name": "Cyber Profile",
            "degree": "B.Tech Cybersecurity",
            "graduation_year": 2027,
            "skills": ["Python", "python", "Linux", "Wireshark"],
            "preferred_roles": ["Security Intern"],
            "preferred_domains": ["Cybersecurity", "OSINT"],
            "email": "student@example.edu",
        }
    )
    ok, errors = validate_profile(p1)
    assert ok is True, errors
    assert p1.skills == ["Python", "Linux", "Wireshark"]

    p2 = normalize_profile(
        {
            "profile_name": "ML Profile",
            "degree": "B.Tech AI",
            "graduation_year": 2027,
            "skills": ["Python", "PyTorch", "SQL"],
            "preferred_roles": ["ML Intern"],
        }
    )
    diff = compare_profiles(p1, p2)
    assert diff["shared_skills"] == ["Python"]
    assert set(diff["unique_to_a"]) == {"Linux", "Wireshark"}
    assert set(diff["unique_to_b"]) == {"PyTorch", "SQL"}
