"""Page 10: Settings, API Status, Live Connection Tests, Scoring Weights, and Execution Stats."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from config import DEFAULT_SCORING_WEIGHTS, get_config, is_cloud_runtime
from core.llm_client import LLMClient
from core.tinyfish_client import TinyFishClient
from database.db import DatabaseManager
from ui.styles import render_hero, render_kpi_card


def render_settings_page(*, db: DatabaseManager) -> None:
    render_hero(
        "Settings & API Status",
        "Inspect TinyFish and LLM service status, run live connection tests, and tune matching weights.",
    )

    cfg = get_config()

    st.subheader("API Integration Status (Credentials Masked & Never Exposed)")
    c1, c2 = st.columns(2)

    with c1:
        with st.container(border=True):
            st.markdown("### TinyFish Discovery & Agent Engine")
            st.write(f"- **API Key:** {'Configured in environment' if cfg.has_tinyfish_key else 'Missing'}")
            st.write(f"- **Base URL:** `{cfg.tinyfish_base_url}`")
            st.write(f"- **Concurrency:** `{cfg.max_concurrent_agents}` worker(s) | **Timeout:** `{cfg.tinyfish_timeout_seconds:.0f}s`")

            if st.button("Test TinyFish Connection", type="primary", use_container_width=True):
                with st.spinner("Testing TinyFish authentication and wallet/runs endpoint..."):
                    tf = TinyFishClient(config=cfg, db=db)
                    res = tf.test_connection()
                    st.session_state["tinyfish_test_result"] = res

            tf_res = st.session_state.get("tinyfish_test_result")
            if tf_res is not None:
                if tf_res.ok:
                    st.success(f"Connected & authenticated in {tf_res.duration_ms} ms ({tf_res.data.get('endpoint', '')}).")
                    wallet = (tf_res.data or {}).get("wallet")
                    if isinstance(wallet, dict) and wallet.get("available_balance") is not None:
                        st.caption(f"Account Balance: {wallet.get('available_balance')} {wallet.get('currency', 'USD')}")
                else:
                    st.error(f"Connection test failed: {tf_res.error_message}")

    with c2:
        with st.container(border=True):
            st.markdown("### Configurable LLM Provider")
            st.write(f"- **API Key:** {'Configured in environment' if cfg.has_llm_key else 'Not configured (deterministic fallback active)'}")
            st.write(f"- **Provider:** `{cfg.llm_provider}` | **Model:** `{cfg.llm_model}`")
            st.write(f"- **Custom Base URL:** `{cfg.llm_base_url or 'Default provider endpoint'}`")

            if st.button("Test LLM Connection", use_container_width=True):
                with st.spinner("Testing structured JSON response from configured LLM..."):
                    llm = LLMClient(config=cfg, db=db)
                    res = llm.test_connection()
                    st.session_state["llm_test_result"] = res

            llm_res = st.session_state.get("llm_test_result")
            if llm_res is not None:
                if llm_res.ok:
                    st.success(f"LLM responded cleanly with validated JSON in {llm_res.duration_ms} ms.")
                else:
                    st.warning(f"LLM unavailable ({llm_res.error_message}). Deterministic fallback remains active.")

    with st.expander("Configuration Instructions (.env & Streamlit Secrets)"):
        st.markdown(
            """
            **Local Development (`.env`):**
            1. Copy `.env.example` to `.env` in the project root.
            2. Set `TINYFISH_API_KEY` (from `https://agent.tinyfish.ai/api-keys`).
            3. Set `LLM_API_KEY` and `LLM_MODEL` (e.g., `gemini-3.8-flash` for Gemini, or set `LLM_PROVIDER=openai` and `LLM_BASE_URL` for any OpenAI-compatible endpoint).

            **Streamlit Community Cloud (`App Settings -> Secrets`):**
            ```toml
            TINYFISH_API_KEY = "your_actual_tinyfish_api_key"
            TINYFISH_BASE_URL = "https://agent.tinyfish.ai"
            LLM_PROVIDER = "gemini"
            LLM_API_KEY = "your_actual_llm_api_key"
            LLM_MODEL = "gemini-3.8-flash"
            ```
            """
        )
        if st.button("Reload .env Configuration"):
            cfg.reload()
            st.success("Reloaded configuration from .env.")
            st.rerun()

    st.info(
        f"**Database Persistence (`SQLite` at `{cfg.database_path.name}`):** "
        + (
            "Running in a cloud container. Local SQLite storage on Streamlit Community Cloud is ephemeral across container restarts or redeployments — export your results/tracker regularly or connect an external PostgreSQL/Supabase backend for permanent multi-user persistence."
            if is_cloud_runtime()
            else "Local SQLite persistence is active. For multi-user cloud deployments where permanent retention across container restarts is required, migrate storage to PostgreSQL or Supabase."
        )
    )

    st.divider()
    st.subheader("Configurable Match Scoring Weights (Normalized to 100%)")
    current_weights = dict(st.session_state.get("scoring_weights") or DEFAULT_SCORING_WEIGHTS)
    with st.form("weights_form"):
        wc1, wc2, wc3, wc4 = st.columns(4)
        new_weights = {}
        keys = list(DEFAULT_SCORING_WEIGHTS.keys())
        cols = [wc1, wc2, wc3, wc4, wc1, wc2, wc3, wc4]
        for idx, k in enumerate(keys):
            with cols[idx]:
                new_weights[k] = st.number_input(
                    k.replace("_", " ").title(),
                    min_value=0,
                    max_value=100,
                    value=int(current_weights.get(k, DEFAULT_SCORING_WEIGHTS[k])),
                    step=1,
                )
        b_save, b_def = st.columns(2)
        with b_save:
            if st.form_submit_button("Apply Scoring Weights", type="primary", use_container_width=True):
                st.session_state["scoring_weights"] = new_weights
                st.success(f"Weights updated (sum = {sum(new_weights.values())}; automatically normalized to 100).")
        with b_def:
            if st.form_submit_button("Restore Default Weights (30/20/15/10/10/5/5/5)", use_container_width=True):
                st.session_state["scoring_weights"] = dict(DEFAULT_SCORING_WEIGHTS)
                st.rerun()

    st.divider()
    st.subheader("API Execution Statistics & Recent Logs")
    stats = db.get_api_stats()
    by_svc = stats.get("by_service", {})
    if by_svc:
        cols = st.columns(min(4, len(by_svc)))
        for idx, (svc, info) in enumerate(by_svc.items()):
            with cols[idx % len(cols)]:
                render_kpi_card(f"{svc}", f"{info['success']} ok / {info['failed']} err ({info['avg_duration_ms']}ms)")
    else:
        st.caption("No API calls logged yet.")

    logs = db.list_api_logs(limit=25)
    if logs:
        df = pd.DataFrame(
            [
                {
                    "Time": r["created_at"][:19],
                    "Service": r["service"],
                    "Operation": r["operation"],
                    "Status": r["status"],
                    "Duration (ms)": r["duration_ms"],
                    "HTTP": r["http_status"] or "-",
                    "Error": r["error_message"],
                }
                for r in logs
            ]
        )
        st.dataframe(df, use_container_width=True, hide_index=True)

    st.divider()
    with st.expander("Database Maintenance"):
        if st.button("Clear Cached Discovered Internships"):
            db.clear_internships()
            st.warning("Cleared discovered internships table.")
            st.rerun()
