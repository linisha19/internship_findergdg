"""Tests for query generation across 3 modes and DiscoveryEngine partial-failure resilience."""

from types import SimpleNamespace
from unittest.mock import MagicMock

from core.discovery_engine import DiscoveryEngine
from core.profile_parser import normalize_profile
from core.query_generator import generate_discovery_queries
from core.tinyfish_client import TinyFishCallResult, TinyFishClient
from database.db import DatabaseManager


def _sample_profile(mode: str = "hybrid"):
    return normalize_profile(
        {
            "id": "prof_disc",
            "profile_name": "Discovery Test",
            "degree": "B.Tech Computer Science",
            "graduation_year": 2027,
            "skills": ["Python", "FastAPI", "Docker"],
            "preferred_roles": ["Backend Engineering Intern"],
            "preferred_domains": ["Software Development"],
            "preferred_locations": ["Remote"],
            "preferred_companies": ["Cloudflare", "https://boards.greenhouse.io/anthropic"],
            "search_mode": mode,
        }
    )


def test_query_generation_all_three_modes():
    q_disc = generate_discovery_queries(_sample_profile("discover"), search_mode="discover")
    assert len(q_disc) >= 2
    assert all(q.mode_tag == "discover" for q in q_disc)

    q_targ = generate_discovery_queries(_sample_profile("target"), search_mode="target")
    assert len(q_targ) >= 2
    assert all(q.mode_tag == "target" for q in q_targ)

    q_hyb = generate_discovery_queries(_sample_profile("hybrid"), search_mode="hybrid", max_queries=6)
    tags = {q.mode_tag for q in q_hyb}
    assert tags == {"target", "discover"}


def test_discovery_engine_handles_partial_api_failures(tmp_path):
    db = DatabaseManager(tmp_path / "disc.db")
    profile = _sample_profile("hybrid")
    db.save_profile(profile)

    tf_client = MagicMock(spec=TinyFishClient)
    tf_client.is_configured = True
    tf_client._sdk_client = None

    # First search query fails; second succeeds!
    tf_client.search.side_effect = [
        TinyFishCallResult(ok=False, error_message="Temporary timeout", error_code="TIMEOUT"),
        TinyFishCallResult(
            ok=True,
            data=SimpleNamespace(
                total_results=2,
                results=[
                    SimpleNamespace(
                        position=1,
                        site_name="boards.greenhouse.io",
                        title="Backend Intern - Acme",
                        url="https://boards.greenhouse.io/acme/jobs/12345",
                        snippet="Python FastAPI intern",
                    ),
                    SimpleNamespace(
                        position=2,
                        site_name="jobs.lever.co",
                        title="Broken Listing",
                        url="https://jobs.lever.co/broken/999",
                        snippet="Software intern",
                    ),
                ],
            ),
        ),
    ]

    def _fake_run_agent(*, url, **kwargs):
        if "broken" in url:
            return TinyFishCallResult(ok=False, error_message="Site blocked", error_code="TIMEOUT")
        if kwargs.get("use_streaming", True):
            return TinyFishCallResult(
                ok=True,
                data={
                    "page_status": "accessible",
                    "listings": [
                        {
                            "company": "Acme Corp",
                            "role_title": "Backend Engineering Intern",
                            "employment_type": "Internship",
                            "location": "Remote",
                            "work_mode": "Remote",
                            "duration": "3 months",
                            "stipend": "$4000/month",
                            "eligibility": "B.Tech students graduating in 2027",
                            "degree_requirements": ["Bachelor's"],
                            "graduation_year_requirements": ["2027"],
                            "skills_required": ["Python", "FastAPI"],
                            "preferred_skills": ["Docker"],
                            "deadline": "2027-02-01",
                            "apply_url": "https://boards.greenhouse.io/acme/jobs/12345",
                            "is_open": True,
                            "description_excerpt": "Build backend APIs in Python and FastAPI.",
                        }
                    ],
                },
            )
        return TinyFishCallResult(
            ok=True,
            data={"page_available": True, "apply_button_present": True, "verification_status": "Open"},
        )

    tf_client.run_agent.side_effect = _fake_run_agent
    tf_client.fetch_contents.return_value = TinyFishCallResult(
        ok=True,
        data=SimpleNamespace(results=[], errors=[]),
    )

    engine = DiscoveryEngine(tinyfish_client=tf_client, db=db)
    run_res = engine.run_discovery(profile, search_mode="discover", max_queries=2, max_agent_visits=3, verify_top_n=1)

    assert run_res.ok is True
    assert len(run_res.listings) == 1
    assert run_res.listings[0].company == "Acme"
    assert run_res.listings[0].verification_status == "Open"
    assert run_res.tasks_failed >= 1
    assert len(db.list_internships()) == 1


def test_discovery_uses_fetch_before_agent_and_skips_unnecessary_agent_calls(tmp_path):
    db = DatabaseManager(tmp_path / "fetch_first.db")
    profile = _sample_profile("discover")
    db.save_profile(profile)

    tf_client = MagicMock(spec=TinyFishClient)
    tf_client.is_configured = True
    tf_client._sdk_client = None
    tf_client.search.return_value = TinyFishCallResult(
        ok=True,
        data=SimpleNamespace(
            total_results=1,
            results=[
                SimpleNamespace(
                    position=1,
                    site_name="job-boards.greenhouse.io",
                    title="Backend Engineering Intern",
                    url="https://job-boards.greenhouse.io/stripe/jobs/987654",
                    snippet="Python FastAPI intern",
                )
            ],
        ),
    )
    tf_client.fetch_contents.return_value = TinyFishCallResult(
        ok=True,
        data=SimpleNamespace(
            results=[
                SimpleNamespace(
                    url="https://job-boards.greenhouse.io/stripe/jobs/987654",
                    final_url="https://job-boards.greenhouse.io/stripe/jobs/987654",
                    title="Backend Engineering Intern",
                    text=(
                        "# Backend Engineering Intern\n"
                        "Location: Remote\n"
                        "Duration: 12 weeks\n"
                        "### About the Role\n"
                        "Build distributed APIs in Python, FastAPI, and Docker for Stripe's core payments platform. "
                        "Pursuing Bachelor's degree in Computer Science graduating in 2027. Apply now."
                    ),
                    links=["https://job-boards.greenhouse.io/stripe/jobs/987654#app"],
                    latency_ms=40.0,
                )
            ],
            errors=[],
        ),
    )

    engine = DiscoveryEngine(tinyfish_client=tf_client, db=db)
    run_res = engine.run_discovery(profile, search_mode="discover", max_queries=1, max_agent_visits=3, verify_top_n=1)

    assert run_res.ok is True
    assert len(run_res.listings) == 1
    assert run_res.listings[0].company == "Stripe"
    assert run_res.listings[0].verification_status == "Open"
    assert run_res.listings[0].match_score > 0
    # Neither extraction nor verification needed paid TinyAgent because TinyFetch succeeded cleanly!
    assert tf_client.run_agent.call_count == 0
