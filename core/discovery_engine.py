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
from core.tinyagent_engine import AgentVisitOutcome, TinyAgentEngine
from core.tinyfetch_engine import TinyFetchEngine
from core.tinyfish_client import TinyFishClient
from core.tinysearch_engine import CandidateListing, TinySearchEngine
from core.verification import VerificationEngine
from database.db import DatabaseManager
from database.models import InternshipListing, ResumeAnalysisResult, SearchHistoryRecord, StudentProfile
from utils.logger import get_logger, redact_secrets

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
class StageDiagnostic:
    stage_index: int
    stage_name: str
    status: str  # SUCCESS | PARTIAL | FAILED | SKIPPED
    tasks_processed: int = 0
    tasks_succeeded: int = 0
    tasks_failed: int = 0
    duration_seconds: float = 0.0
    error_summary: str = ""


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
    stage_diagnostics: List[StageDiagnostic] = field(default_factory=list)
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
        self.fetch_engine = TinyFetchEngine(tinyfish_client)
        self.agent_engine = TinyAgentEngine(tinyfish_client, max_workers=self.config.max_concurrent_agents)
        self.extraction_engine = ExtractionEngine(llm_client=llm_client)
        self.verification_engine = VerificationEngine(
            self.agent_engine,
            fetch_engine=self.fetch_engine,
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

        def _record_stage(
            idx: int,
            *,
            status: str,
            processed: int,
            succeeded: int,
            failed: int,
            stage_start: float,
            error_summary: str = "",
        ) -> None:
            result.stage_diagnostics.append(
                StageDiagnostic(
                    stage_index=idx,
                    stage_name=PIPELINE_STAGES[idx],
                    status=status,
                    tasks_processed=processed,
                    tasks_succeeded=succeeded,
                    tasks_failed=failed,
                    duration_seconds=round(time.perf_counter() - stage_start, 3),
                    error_summary=redact_secrets(error_summary)[:400],
                )
            )

        if not self.tinyfish_client.is_configured and self.tinyfish_client._sdk_client is None:
            err = "TinyFish API key is not configured. Add TINYFISH_API_KEY in .env and verify in Settings."
            result.errors.append(err)
            _emit(0, err)
            _record_stage(0, status="FAILED", processed=1, succeeded=0, failed=1, stage_start=start, error_summary=err)
            return result

        # STEP 1: Analysing profile
        s0 = time.perf_counter()
        _emit(0, summarize_profile_for_llm(profile).replace("\n", " | "))
        _record_stage(0, status="SUCCESS", processed=1, succeeded=1, failed=0, stage_start=s0)

        # STEP 2: Generating queries
        s1 = time.perf_counter()
        query_specs: List[SearchQuerySpec] = generate_discovery_queries(
            profile,
            search_mode=mode,
            target_companies_input=targets,
            max_queries=max_queries or self.config.max_search_queries,
        )
        result.queries_executed = [q.query for q in query_specs]
        _emit(1, f"Generated {len(query_specs)} live search query(ies) for mode '{mode}'.")

        if not query_specs:
            err = "No search queries could be generated. Add preferred roles, skills, or target companies."
            result.errors.append(err)
            _record_stage(1, status="FAILED", processed=1, succeeded=0, failed=1, stage_start=s1, error_summary=err)
            return result
        _record_stage(1, status="SUCCESS", processed=len(query_specs), succeeded=len(query_specs), failed=0, stage_start=s1)

        # STEP 3: Discovering listings via TinySearch
        s2 = time.perf_counter()
        _emit(2, "Running TinySearch queries across web and ATS domains...")
        search_batch = self.search_engine.discover_candidates(
            query_specs,
            on_log=lambda txt: result.stage_logs.append(txt),
        )
        tasks_submitted += search_batch.queries_submitted
        tasks_succeeded += search_batch.queries_succeeded
        tasks_failed += search_batch.queries_failed
        safe_search_errors = [redact_secrets(e) for e in search_batch.errors]
        result.errors.extend(safe_search_errors)
        result.candidates_found = len(search_batch.candidates)
        _emit(
            2,
            f"Discovered {len(search_batch.candidates)} candidate URL(s) "
            f"({search_batch.queries_succeeded}/{search_batch.queries_submitted} queries succeeded).",
        )
        s2_status = (
            "SUCCESS"
            if search_batch.queries_failed == 0
            else ("PARTIAL" if search_batch.queries_succeeded > 0 else "FAILED")
        )
        _record_stage(
            2,
            status=s2_status,
            processed=search_batch.queries_submitted,
            succeeded=search_batch.queries_succeeded,
            failed=search_batch.queries_failed,
            stage_start=s2,
            error_summary="; ".join(safe_search_errors[:3]),
        )

        # STEP 4 & 5: TinyFetch first (up to 20 URLs), then selective TinyAgent only if needed
        s3 = time.perf_counter()
        visit_limit = max_agent_visits or self.config.max_agent_visits_per_search
        fetch_cap = min(20, max(visit_limit * 3, 16))
        candidates: List[CandidateListing] = search_batch.candidates[:fetch_cap]

        fetch_outcomes: List[AgentVisitOutcome] = []
        fetch_extracted = []
        agent_queue: List[CandidateListing] = []
        fetch_errors: List[str] = []

        if candidates and not (search_batch.fatal_error_code and search_batch.queries_succeeded == 0):
            _emit(3, f"Fetching {len(candidates)} discovered URL(s) via TinyFetch before running TinyAgent...")
            tasks_submitted += len(candidates)
            fetch_batch = self.fetch_engine.fetch_candidates(
                candidates,
                purpose=f"Fetch internship pages for {', '.join(profile.preferred_roles[:2]) or 'internship'}",
                on_progress=lambda done, total, msg: _emit(3, f"[{done}/{total}] {msg}"),
            )
            fetch_outcomes = fetch_batch.fetch_outcomes
            tasks_succeeded += fetch_batch.extracted_via_fetch
            tasks_failed += fetch_batch.fetch_failed
            for fe in fetch_batch.errors:
                safe_fe = redact_secrets(f"Fetch failure: {fe}")
                fetch_errors.append(safe_fe)
                result.errors.append(safe_fe)

            if fetch_batch.fatal_error_code:
                agent_queue = []
                _emit(3, f"TinyFetch halted due to account error ({fetch_batch.fatal_error_code}); skipping TinyAgent.")
            else:
                fetch_extracted = self.extraction_engine.extract_from_outcomes(
                    fetch_outcomes,
                    search_mode=mode,
                    use_llm_enrichment=bool(self.llm_client and self.llm_client.is_configured),
                )
                direct_portals = [c for c in fetch_batch.agent_candidates if c.position == 0]
                if len(fetch_extracted) >= 3 and not direct_portals:
                    agent_queue = []
                    _emit(
                        3,
                        f"TinyFetch already extracted {len(fetch_extracted)} valid internship(s); "
                        "skipping paid TinyAgent escalation to save credits and latency.",
                    )
                else:
                    agent_cap = min(visit_limit, 2)
                    prioritized_agent = direct_portals + [c for c in fetch_batch.agent_candidates if c not in direct_portals]
                    agent_queue = prioritized_agent[:agent_cap]
                    _emit(
                        3,
                        f"TinyFetch extracted {len(fetch_extracted)} internship(s); "
                        f"escalating {len(agent_queue)} URL(s) selectively to TinyAgent.",
                    )
        elif search_batch.fatal_error_code:
            _emit(3, f"Skipped Fetch and TinyAgent due to fatal Search error ({search_batch.fatal_error_code}).")
        else:
            _emit(3, "No candidate URLs discovered to fetch.")

        agent_errors: List[str] = []
        agent_ok_count = 0
        agent_fail_count = 0

        def _agent_cb(done: int, total: int, outcome) -> None:
            nonlocal tasks_succeeded, tasks_failed, agent_ok_count, agent_fail_count
            if outcome.ok:
                tasks_succeeded += 1
                agent_ok_count += 1
            else:
                tasks_failed += 1
                agent_fail_count += 1
                if outcome.error_message:
                    tag = "Page access failure" if outcome.blocked_reason else f"Agent failure ({outcome.error_code or 'ERROR'})"
                    safe_err = redact_secrets(f"{tag} on {outcome.candidate.url}: {outcome.error_message}")
                    result.errors.append(safe_err)
                    agent_errors.append(safe_err)
            _emit(
                4,
                f"TinyAgent visited {done}/{total}: {outcome.candidate.source_domain} "
                f"({'extracted ' + str(len(outcome.extracted_items)) if outcome.ok else 'failed'})",
            )

        s4 = time.perf_counter()
        if agent_queue:
            tasks_submitted += len(agent_queue)
            agent_outcomes = self.agent_engine.visit_candidates(
                agent_queue,
                role_hints=profile.preferred_roles,
                max_visits=len(agent_queue),
                on_progress=_agent_cb,
            )
            agent_extracted = self.extraction_engine.extract_from_outcomes(
                agent_outcomes,
                search_mode=mode,
                use_llm_enrichment=bool(self.llm_client and self.llm_client.is_configured),
            )
        else:
            agent_outcomes = []
            agent_extracted = []
            _emit(4, "No pages required selective TinyAgent browser automation.")

        fetch_ok_count = sum(1 for o in fetch_outcomes if o.ok)
        _record_stage(
            3,
            status=("SKIPPED" if not candidates else ("SUCCESS" if not fetch_errors else ("PARTIAL" if (fetch_ok_count > 0 or agent_queue) else "FAILED"))),
            processed=len(candidates),
            succeeded=fetch_ok_count,
            failed=len(fetch_errors),
            stage_start=s3,
            error_summary="; ".join(fetch_errors[:3]),
        )

        extracted = [*fetch_extracted, *agent_extracted]
        _emit(4, f"Extracted {len(extracted)} validated internship record(s).", opps=len(extracted))
        s4_processed = len(agent_queue) or len(fetch_outcomes)
        s4_succeeded = agent_ok_count + fetch_ok_count
        s4_status = (
            "SKIPPED"
            if not candidates
            else ("SUCCESS" if (agent_fail_count == 0 and s4_succeeded > 0) else ("PARTIAL" if s4_succeeded > 0 else "FAILED"))
        )
        _record_stage(
            4,
            status=s4_status,
            processed=s4_processed,
            succeeded=s4_succeeded,
            failed=agent_fail_count,
            stage_start=s4,
            error_summary="; ".join(agent_errors[:3]),
        )

        # STEP 6: Deduplicating listings
        s5 = time.perf_counter()
        deduped = deduplicate_internships(extracted)
        _emit(5, f"Deduplicated {len(extracted)} -> {len(deduped)} unique internship(s).", opps=len(deduped))
        _record_stage(
            5,
            status="SUCCESS" if extracted else "SKIPPED",
            processed=len(extracted),
            succeeded=len(deduped),
            failed=0,
            stage_start=s5,
        )

        # STEP 7: Verifying shortlisted openings
        s6 = time.perf_counter()
        if verify_top_n > 0 and deduped:
            verify_count = min(verify_top_n, len(deduped))
            to_revisit = sum(
                1
                for item in deduped[:verify_count]
                if item.verification_status not in ("Open", "Closed") or not item.last_verified_at
            )
            _emit(6, f"Verifying live status of top {verify_count} listing(s) ({to_revisit} live revisit(s))...", opps=len(deduped))
            deduped = self.verification_engine.verify_shortlist(deduped, max_to_verify=verify_count)
            verified_open_or_closed = sum(1 for item in deduped[:verify_count] if item.verification_status in ("Open", "Closed"))
            verify_inconclusive = verify_count - verified_open_or_closed
            tasks_submitted += to_revisit
            live_ok = max(0, to_revisit - max(0, verify_inconclusive))
            tasks_succeeded += live_ok
            _record_stage(
                6,
                status="SUCCESS" if verify_inconclusive == 0 else ("PARTIAL" if verified_open_or_closed > 0 else "FAILED"),
                processed=verify_count,
                succeeded=verified_open_or_closed,
                failed=verify_inconclusive,
                stage_start=s6,
            )
        else:
            _emit(6, "Skipped live revisit verification (0 listings or verification count set to 0).", opps=len(deduped))
            _record_stage(6, status="SKIPPED", processed=0, succeeded=0, failed=0, stage_start=s6)

        # STEP 8: Calculating match scores & eligibility
        s7 = time.perf_counter()
        _emit(7, f"Computing transparent 0-100 match scores and eligibility for {len(deduped)} internship(s)...", opps=len(deduped))
        scored = self.matching_engine.score_all(
            profile,
            deduped,
            resume_analysis=resume_analysis,
            use_llm_for_top_n=3 if (self.llm_client and self.llm_client.is_configured) else 0,
        )
        _record_stage(
            7,
            status="SUCCESS" if deduped else "SKIPPED",
            processed=len(deduped),
            succeeded=len(scored),
            failed=0,
            stage_start=s7,
        )

        # STEP 9: Generating final rankings
        s8 = time.perf_counter()
        ranked = rank_internships(scored, profile=profile, sort_by="highest_match", target_companies=targets)
        _emit(8, f"Finalised rankings for {len(ranked)} internship(s).", opps=len(ranked))
        _record_stage(
            8,
            status="SUCCESS" if scored else "SKIPPED",
            processed=len(scored),
            succeeded=len(ranked),
            failed=0,
            stage_start=s8,
        )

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
