"""Page 4: Live Search Monitor displaying real TinyFish execution stages, task telemetry, and errors."""

from __future__ import annotations

import streamlit as st

from config import get_config
from core.discovery_engine import DiscoveryRunResult, PIPELINE_STAGES
from database.db import DatabaseManager
from ui.styles import render_hero, render_kpi_card


def render_search_monitor(*, db: DatabaseManager) -> None:
    render_hero(
        "Live Search Monitor",
        "Real-time pipeline stages, TinyFish task counters, source coverage, and diagnostic logs.",
    )

    cfg = get_config()
    last_run: DiscoveryRunResult | None = st.session_state.get("last_discovery_run")
    live_stats = st.session_state.get("live_monitor_stats")

    c_conn, c_auth, c_stage, c_dur = st.columns(4)
    with c_conn:
        render_kpi_card("TinyFish Key", "Configured" if cfg.has_tinyfish_key else "Missing")
    with c_auth:
        auth_txt = "Ready" if cfg.has_tinyfish_key else "Not Authenticated"
        if last_run and any("authentication" in e.lower() for e in last_run.errors):
            auth_txt = "Auth Failed"
        render_kpi_card("Auth Status", auth_txt)
    with c_stage:
        stage_lbl = live_stats["stage_name"] if live_stats else ("Completed" if last_run else "Idle")
        render_kpi_card("Current Stage", stage_lbl)
    with c_dur:
        dur = last_run.duration_seconds if last_run else (live_stats["elapsed_seconds"] if live_stats else 0.0)
        render_kpi_card("Execution Duration", f"{dur:.1f}s")

    st.markdown("")
    if last_run:
        m1, m2, m3, m4 = st.columns(4)
        with m1:
            render_kpi_card("Tasks Submitted", last_run.tasks_submitted)
        with m2:
            render_kpi_card("Tasks Succeeded", last_run.tasks_succeeded)
        with m3:
            render_kpi_card("Tasks Failed", last_run.tasks_failed)
        with m4:
            render_kpi_card("Opportunities Discovered", len(last_run.listings))

        st.subheader("9-Stage Discovery Pipeline")
        for idx, stage in enumerate(PIPELINE_STAGES):
            matching_logs = [ln for ln in last_run.stage_logs if ln.startswith(f"[{stage}]")]
            icon = "✅" if matching_logs else "⬜"
            detail = matching_logs[-1].replace(f"[{stage}] ", "") if matching_logs else "Pending / Not executed"
            st.markdown(f"{icon} **{idx + 1}. {stage}** — {detail}")

        if last_run.queries_executed:
            with st.expander("Queries Executed via TinySearch", expanded=True):
                for q in last_run.queries_executed:
                    st.write(f"- `{q}`")

        if last_run.errors:
            st.subheader("Safe API & Site Errors")
            for err in last_run.errors:
                st.error(err)
    else:
        st.info("No search executed in this session yet. Start a search from **Find Internships** to view live telemetry.")

    st.divider()
    st.subheader("Persisted Search History")
    history = db.list_search_history(limit=15)
    if not history:
        st.caption("No historical searches recorded in SQLite.")
    else:
        for h in history:
            with st.expander(
                f"{h.created_at[:19]} | Mode: {h.search_mode} | {h.opportunities_discovered} discovered | "
                f"Tasks {h.tasks_succeeded}/{h.tasks_submitted} ({h.duration_seconds:.1f}s)"
            ):
                st.write("**Queries:**", h.queries_executed)
                if h.target_companies:
                    st.write("**Target Companies:**", h.target_companies)
                if h.error_summary:
                    st.warning(h.error_summary)
