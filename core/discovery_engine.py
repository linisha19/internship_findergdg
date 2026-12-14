"""End-to-end live internship discovery orchestrator."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from config import AppConfig, get_config
from core.deduplication import deduplicate_internships
from core.extraction_engine import ExtractionEngine
from core.llm_client import LLMClient
from core.matching_engine import MatchingEngine
from core.profile_parser import summarize_profile_for_llm
from core.query_generator import SearchQuerySpec, generate_discovery_queries
from core.ranking_engine import rank_internships
from core.tinyagent_engine import TinyAgentEngine
from core.tinyfish_client import TinyFishClient
from core.tinysearch_engine import CandidateListing, TinySearchEngine
from core.verification import VerificationEngine
from database.db import DatabaseManager
from database.models import InternshipListing, ResumeAnalysisResult, SearchHistoryRecord, StudentProfile
from utils.logger import get_logger

logger = get_logger(__name__)

PIPELINE_STAGES = [
    "Analysing profile",
    "Generating queries",
    "Discovering listings",
    "Exploring company career pages",
    "Extracting job descriptions",
    "Deduplicating listings",
    "Verifying openings",
    "Calculating match scores",
    "Generating final rankings",
]


@dataclass
class DiscoveryProgressEvent:
    stage_index: int
    stage_name: str
    detail: str
    tasks_submitted: int = 0
    tasks_succeeded: int = 0
    tasks_failed: int = 0
    opportunities_discovered: int = 0
    elapsed_seconds: float = 0.0


@dataclass
class DiscoveryRunResult:
    ok: bool
    listings: List[InternshipListing] = field(default_factory=list)
    queries_executed: List[str] = field(default_factory=list)
    candidates_found: int = 0
    tasks_submitted: int = 0
    tasks_succeeded: int = 0
    tasks_failed: int = 0
    duration_seconds: float = 0.0
    errors: List[str] = field(default_factory=list)
    stage_logs: List[str] = field(default_factory=list)
    search_history_id: str = ""


class DiscoveryEngine:
    """Executes the 9-step live TinyFish internship discovery, extraction, verification, and ranking pipeline."""

    def __init__(
        self,
        *,
        tinyfish_client: TinyFishClient,
        llm_client: Optional[LLMClient] = None,
        db: Optional[DatabaseManager] = None,
        config: Optional[AppConfig] = None,
        scoring_weights: Optional[Dict[str, int]] = None,
    ) -> None:
        self.config = config or get_config()
        self.tinyfish_client = tinyfish_client
        self.llm_client = llm_client
        self.db = db
        self.search_engine = TinySearchEngine(tinyfish_client)
        self.agent_engine = TinyAgentEngine(tinyfish_client, max_workers=self.config.max_concurrent_agents)
        self.extraction_engine = ExtractionEngine(llm_client=llm_client)
        self.verification_engine = VerificationEngine(
            self.agent_engine,
            ttl_minutes=self.config.verification_ttl_minutes,
            max_workers=self.config.max_concurrent_agents,
        )
        self.matching_engine = MatchingEngine(weights=scoring_weights, llm_client=llm_client)

    def run_discovery(
        self,
        profile: StudentProfile,
        *,
        search_mode: Optional[str] = None,
        target_companies: Optional[List[str]] = None,
        resume_analysis: Optional[ResumeAnalysisResult] = None,
        max_queries: Optional[int] = None,
        max_agent_visits: Optional[int] = None,
        verify_top_n: int = 5,
        on_progress: Optional[Callable[[DiscoveryProgressEvent], None]] = None,
    ) -> DiscoveryRunResult:
        start = time.perf_counter()
        mode = (search_mode or profile.search_mode or "hybrid").lower()
        targets = target_companies if target_companies is not None else profile.preferred_companies

        result = DiscoveryRunResult(ok=False)
        tasks_submitted = 0
        tasks_succeeded = 0
        tasks_failed = 0

        def _emit(idx: int, detail: str, opps: int = 0) -> None:
            msg = f"[{PIPELINE_STAGES[idx]}] {detail}"
            result.stage_logs.append(msg)
            if on_progress:
                on_progress(
                    DiscoveryProgressEvent(
                        stage_index=idx,
                        stage_name=PIPELINE_STAGES[idx],
                        detail=detail,
                        tasks_submitted=tasks_submitted,
                        tasks_succeeded=tasks_succeeded,
                        tasks_failed=tasks_failed,
                        opportunities_discovered=opps,
                        elapsed_seconds=round(time.perf_counter() - start, 2),
                    )
                )

        if not self.tinyfish_client.is_configured and self.tinyfish_client._sdk_client is None:
            err = "TinyFish API key is not configured. Add TINYFISH_API_KEY in .env and verify in Settings."
            result.errors.append(err)
            _emit(0, err)
            return result

        # STEP 1: Analysing profile
        _emit(0, summarize_profile_for_llm(profile).replace("\n", " | "))

        # STEP 2: Generating queries
        query_specs: List[SearchQuerySpec] = generate_discovery_queries(
            profile,
            search_mode=mode,
            target_companies_input=targets,
            max_queries=max_queries or self.config.max_search_queries,
        )
        result.queries_executed = [q.query for q in query_specs]
        _emit(1, f"Generated {len(query_specs)} live search query(ies) for mode '{mode}'.")

        if not query_specs:
            result.errors.append("No search queries could be generated. Add preferred roles, skills, or target companies.")
            return result

        # STEP 3: Discovering listings via TinySearch
        _emit(2, "Running TinySearch queries across web and ATS domains...")
        search_batch = self.search_engine.discover_candidates(
            query_specs,
            on_log=lambda txt: result.stage_logs.append(txt),
        )
        tasks_submitted += search_batch.queries_submitted
        tasks_succeeded += search_batch.queries_succeeded
        tasks_failed += search_batch.queries_failed
        result.errors.extend(search_batch.errors)
        result.candidates_found = len(search_batch.candidates)
        _emit(
            2,
            f"Discovered {len(search_batch.candidates)} candidate URL(s) "
            f"({search_batch.queries_succeeded}/{search_batch.queries_submitted} queries succeeded).",
        )

        # STEP 4 & 5: Exploring company career pages & extracting job descriptions with TinyAgent
        visit_limit = max_agent_visits or self.config.max_agent_visits_per_search
        candidates: List[CandidateListing] = search_batch.candidates[:visit_limit]

        career_pages = [c for c in candidates if c.source_type == "Official Career Page" or c.position == 0]
        _emit(3, f"Visiting {len(career_pages)} company career portal(s) and {len(candidates) - len(career_pages)} direct listing(s) via TinyAgent...")

        def _agent_cb(done: int, total: int, outcome) -> None:
            nonlocal tasks_succeeded, tasks_failed
            if outcome.ok:
                tasks_succeeded += 1
            else:
                tasks_failed += 1
                if outcome.error_message:
                    result.errors.append(f"{outcome.candidate.url}: {outcome.error_message}")
            _emit(
                4,
                f"Visited {done}/{total}: {outcome.candidate.source_domain} "
                f"({'extracted ' + str(len(outcome.extracted_items)) if outcome.ok else 'failed'})",
            )

        tasks_submitted += len(candidates)
        outcomes = self.agent_engine.visit_candidates(
            candidates,
            role_hints=profile.preferred_roles,
            max_visits=visit_limit,
            on_progress=_agent_cb,
        )

        extracted = self.extraction_engine.extract_from_outcomes(
            outcomes,
            search_mode=mode,
            use_llm_enrichment=bool(self.llm_client and self.llm_client.is_configured),
        )
        _emit(4, f"Extracted {len(extracted)} validated internship record(s).", opps=len(extracted))

        # STEP 6: Deduplicating listings
        deduped = deduplicate_internships(extracted)
        _emit(5, f"Deduplicated {len(extracted)} -> {len(deduped)} unique internship(s).", opps=len(deduped))

        # STEP 7: Verifying shortlisted openings
        if verify_top_n > 0 and deduped:
            verify_count = min(verify_top_n, len(deduped))
            tasks_submitted += verify_count
            _emit(6, f"Verifying live status of top {verify_count} listing(s) via TinyAgent...", opps=len(deduped))
            deduped = self.verification_engine.verify_shortlist(deduped, max_to_verify=verify_count)
            tasks_succeeded += verify_count
        else:
            _emit(6, "Skipped live revisit verification (0 listings or verification count set to 0).", opps=len(deduped))

        # STEP 8: Calculating match scores & eligibility
        _emit(7, f"Computing transparent 0-100 match scores and eligibility for {len(deduped)} internship(s)...", opps=len(deduped))
        scored = self.matching_engine.score_all(
            profile,
            deduped,
            resume_analysis=resume_analysis,
            use_llm_for_top_n=3 if (self.llm_client and self.llm_client.is_configured) else 0,
        )

        # STEP 9: Generating final rankings
        ranked = rank_internships(scored, profile=profile, sort_by="highest_match", target_companies=targets)
        _emit(8, f"Finalised rankings for {len(ranked)} internship(s).", opps=len(ranked))

        result.ok = len(ranked) > 0 or tasks_succeeded > 0
        result.listings = ranked
        result.tasks_submitted = tasks_submitted
        result.tasks_succeeded = tasks_succeeded
        result.tasks_failed = tasks_failed
        result.duration_seconds = round(time.perf_counter() - start, 2)

        # Persist discovered internships & search history to SQLite
        if self.db:
            if ranked:
                self.db.upsert_internships(ranked)
            hist = self.db.save_search_history(
                SearchHistoryRecord(
                    id="",
                    profile_id=profile.id,
                    search_mode=mode,
                    queries_executed=result.queries_executed,
                    target_companies=targets,
                    tasks_submitted=tasks_submitted,
                    tasks_succeeded=tasks_succeeded,
                    tasks_failed=tasks_failed,
                    opportunities_discovered=len(ranked),
                    duration_seconds=result.duration_seconds,
                    status="COMPLETED" if result.ok else "FAILED",
                    error_summary="; ".join(result.errors[:5]),
                )
            )
            result.search_history_id = hist.id

        return result
