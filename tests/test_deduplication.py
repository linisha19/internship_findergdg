"""Tests for cross-posted internship deduplication and source prioritization."""

from core.deduplication import deduplicate_internships
from database.models import InternshipListing


def test_deduplicate_merges_cross_posts_and_prefers_official_source():
    board_post = InternshipListing(
        id="int_1",
        company="Cloudflare",
        role_title="Security Intern (Summer 2027)",
        source_type="Job Board",
        source_domain="linkedin.com",
        source_url="https://www.linkedin.com/jobs/view/12345",
        location="Remote",
        skills_required=["Python"],
        stipend="Not stated",
        description_excerpt="Work on DNS security and threat detection using Python and Linux.",
        confidence=0.7,
    )
    official_post = InternshipListing(
        id="int_2",
        company="Cloudflare",
        role_title="Security Intern",
        source_type="Official ATS",
        source_domain="boards.greenhouse.io",
        source_url="https://boards.greenhouse.io/cloudflare/jobs/998877",
        location="Remote",
        skills_required=["Linux", "SIEM"],
        stipend="$45/hr",
        description_excerpt="Work on DNS security and threat detection using Python, Linux, and SIEM.",
        ats_job_id="998877",
        confidence=0.88,
    )
    distinct_location = InternshipListing(
        id="int_3",
        company="Cloudflare",
        role_title="Security Intern",
        source_type="Official ATS",
        source_domain="boards.greenhouse.io",
        source_url="https://boards.greenhouse.io/cloudflare/jobs/998888",
        location="London, UK",
        skills_required=["Python", "Linux"],
        ats_job_id="998888",
        confidence=0.88,
    )

    deduped = deduplicate_internships([board_post, official_post, distinct_location])
    assert len(deduped) == 2

    merged_remote = next(x for x in deduped if x.location == "Remote")
    assert merged_remote.source_type == "Official ATS"
    assert merged_remote.preferred_source == "https://boards.greenhouse.io/cloudflare/jobs/998877"
    assert set(merged_remote.all_source_urls) == {
        "https://boards.greenhouse.io/cloudflare/jobs/998877",
        "https://www.linkedin.com/jobs/view/12345",
    }
    assert set(merged_remote.skills_required) == {"Python", "Linux", "SIEM"}
    assert merged_remote.stipend == "$45/hr"
