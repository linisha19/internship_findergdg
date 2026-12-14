"""Page 3: Find Internships across Discover For Me, My Target Companies, and Hybrid modes."""

from __future__ import annotations

from typing import Callable, Optional

import streamlit as st

from config import SEARCH_MODES, get_config
from core.discovery_engine import DiscoveryEngine, DiscoveryProgressEvent, PIPELINE_STAGES
from core.llm_client import LLMClient
from core.tinyfish_client import TinyFishClient
from database.db import DatabaseManager
from database.models import ResumeAnalysisResult, StudentProfile
from ui.styles import render_hero
from utils.validators import clean_string_list


def render_search_page(
    *,
    db: DatabaseManager,
    profile: Optional[StudentProfile],
    resume_analysis: Optional[ResumeAnalysisResult],
    on_navigate: Callable[[str], None],
) -> None:
    render_hero(
        "Find Live Internships",
        "Run live TinySearch discovery and TinyAgent career-page extraction across three search modes.",
    )

    if not profile:
        st.warning("Please create and save a Student Profile before launching a live internship search.")
        if st.button("Go to Student Profile", type="primary"):
            on_navigate("Student Profile")
            st.rerun()
        return

    cfg = get_config()
    if not cfg.has_tinyfish_key:
        st.error("TINYFISH_API_KEY is missing in your environment (.env). Add a valid key in Settings or .env to run live searches.")

    mode_keys = list(SEARCH_MODES.keys())
    default_idx = mode_keys.index(profile.search_mode) if profile.search_mode in mode_keys else mode_keys.index("hybrid")

    selected_mode = st.radio(
        "Select Discovery Mode",
        options=mode_keys,
        index=default_idx,
        format_func=lambda k: SEARCH_MODES[k],
        horizontal=True,
    )

    if selected_mode == "discover":
        st.caption("Mode A: Dynamically discovers live internships across ATS & job portals based on your profile.")
    elif selected_mode == "target":
        st.caption("Mode B: Focuses specifically on the companies and career portal URLs you provide below.")
    else:
        st.caption("Mode C (Recommended): Prioritises your target companies while discovering other strong opportunities.")

    target_raw = ""
    if selected_mode in ("target", "hybrid"):
        target_raw = st.text_area(
            "Target Companies or Career Portal URLs (comma or newline separated)",
            value="\n".join(profile.preferred_companies),
            placeholder="Cloudflare\nStripe\nhttps://boards.greenhouse.io/anthropic",
            height=90,
        )

    with st.expander("Search Preferences & Execution Controls", expanded=False):
        c1, c2, c3 = st.columns(3)
        with c1:
            max_queries = st.slider("Max Search Queries", min_value=1, max_value=8, value=3)
        with c2:
            max_visits = st.slider("Max Pages to Visit via TinyAgent", min_value=1, max_value=15, value=2)
        with c3:
            verify_top_n = st.slider("Shortlisted Listings to Re-verify Live", min_value=0, max_value=8, value=2)

        override_location = st.text_input(
            "Location Override (optional)",
            value=", ".join(profile.preferred_locations),
        )
        override_work_mode = st.selectbox(
            "Work Mode Override",
            options=["Any", "Remote", "Hybrid", "Onsite"],
            index=["Any", "Remote", "Hybrid", "Onsite"].index(
                profile.work_mode if profile.work_mode in ("Any", "Remote", "Hybrid", "Onsite") else "Any"
            ),
        )

    # Clear any stale lock left behind by a disconnected or interrupted Streamlit rerun.
    if st.session_state.get("search_in_progress"):
        st.session_state["search_in_progress"] = False

    clicked = st.button(
        "Find Internships Now",
        type="primary",
        disabled=not cfg.has_tinyfish_key,
        use_container_width=True,
    )

    if clicked:
        targets = clean_string_list(target_raw) if selected_mode in ("target", "hybrid") else []
        if selected_mode == "target" and not targets:
            st.error("Mode B (My Target Companies) requires at least one company name or career URL.")
            return

        # Apply search-scoped overrides without mutating saved profile unexpectedly unless persisted
        search_profile = profile.model_copy(deep=True)
        search_profile.search_mode = selected_mode
        if override_location.strip():
            search_profile.preferred_locations = clean_string_list(override_location)
        search_profile.work_mode = override_work_mode
        if targets:
            search_profile.preferred_companies = targets

        st.session_state["search_in_progress"] = True
        st.session_state["live_monitor_logs"] = []
        st.session_state["live_monitor_stats"] = {
            "stage_index": 0,
            "stage_name": PIPELINE_STAGES[0],
            "tasks_submitted": 0,
            "tasks_succeeded": 0,
            "tasks_failed": 0,
            "opportunities_discovered": 0,
            "elapsed_seconds": 0.0,
            "errors": [],
        }

        progress_bar = st.progress(0, text="Starting live TinyFish discovery pipeline...")
        status_box = st.empty()
        log_box = st.empty()

        def _on_progress(ev: DiscoveryProgressEvent) -> None:
            pct = int(((ev.stage_index + 1) / len(PIPELINE_STAGES)) * 100)
            progress_bar.progress(min(100, pct), text=f"Stage {ev.stage_index + 1}/{len(PIPELINE_STAGES)}: {ev.stage_name}")
            st.session_state["live_monitor_logs"].append(f"[{ev.stage_name}] {ev.detail}")
            st.session_state["live_monitor_stats"] = {
                "stage_index": ev.stage_index,
                "stage_name": ev.stage_name,
                "tasks_submitted": ev.tasks_submitted,
                "tasks_succeeded": ev.tasks_succeeded,
                "tasks_failed": ev.tasks_failed,
                "opportunities_discovered": ev.opportunities_discovered,
                "elapsed_seconds": ev.elapsed_seconds,
                "errors": [],
            }
            status_box.info(
                f"**{ev.stage_name}**: {ev.detail} | "
                f"Tasks: {ev.tasks_succeeded}/{ev.tasks_submitted} succeeded ({ev.tasks_failed} failed) | "
                f"Elapsed: {ev.elapsed_seconds}s"
            )
            log_box.code("\n".join(st.session_state["live_monitor_logs"][-12:]), language="text")

        try:
            tf_client = TinyFishClient(config=cfg, db=db)
            llm_client = LLMClient(config=cfg, db=db)
            weights = st.session_state.get("scoring_weights")
            engine = DiscoveryEngine(
                tinyfish_client=tf_client,
                llm_client=llm_client,
                db=db,
                config=cfg,
                scoring_weights=weights,
            )
            run_res = engine.run_discovery(
                search_profile,
                search_mode=selected_mode,
                target_companies=targets,
                resume_analysis=resume_analysis,
                max_queries=max_queries,
                max_agent_visits=max_visits,
                verify_top_n=verify_top_n,
                on_progress=_on_progress,
            )
            st.session_state["last_discovery_run"] = run_res
            st.session_state["live_monitor_stats"]["errors"] = run_res.errors
            st.session_state["live_monitor_stats"]["elapsed_seconds"] = run_res.duration_seconds
            st.session_state["live_monitor_stats"]["opportunities_discovered"] = len(run_res.listings)
        finally:
            st.session_state["search_in_progress"] = False

    run_res = st.session_state.get("last_discovery_run")
    if run_res is not None:
        if run_res.listings:
            st.success(
                f"Discovered {len(run_res.listings)} verified/ranked internship(s) in {run_res.duration_seconds:.1f}s!"
            )
            for item in run_res.listings[:6]:
                st.markdown(
                    f"- **{item.role_title}** at **{item.company}** | "
                    f"Match: `{item.match_score}/100` | {item.location} | "
                    f"Status: `{item.verification_status}` | [Apply]({item.apply_url})"
                )
            c_res, c_mon = st.columns(2)
            with c_res:
                if st.button("View Internship Results", key="search_view_results_btn", type="primary", use_container_width=True):
                    on_navigate("Internship Results")
                    st.rerun()
            with c_mon:
                if st.button("Open Live Search Monitor", key="search_open_monitor_btn", use_container_width=True):
                    on_navigate("Live Search Monitor")
                    st.rerun()
        else:
            st.warning(
                "Live search completed with 0 matching internship listings. "
                "Try broadening roles, increasing Max Pages to Visit, or reviewing errors in Live Search Monitor."
            )
        if getattr(run_res, "stage_diagnostics", None) or run_res.errors:
            with st.expander("Stage-Level Execution Diagnostics", expanded=not bool(run_res.listings)):
                if getattr(run_res, "stage_diagnostics", None):
                    import pandas as pd

                    st.dataframe(
                        pd.DataFrame(
                            [
                                {
                                    "Stage": f"{d.stage_index + 1}. {d.stage_name}",
                                    "Status": d.status,
                                    "Processed": d.tasks_processed,
                                    "Succeeded": d.tasks_succeeded,
                                    "Failed": d.tasks_failed,
                                    "Duration (s)": d.duration_seconds,
                                    "Error Summary": d.error_summary or "-",
                                }
                                for d in run_res.stage_diagnostics
                            ]
                        ),
                        use_container_width=True,
                        hide_index=True,
                    )
                for err in run_res.errors:
                    st.write(f"- {err}")
