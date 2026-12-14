"""Main Streamlit entry point featuring the Interactive AI Robot and Laptop Workstation."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import streamlit as st

from config import DEFAULT_SCORING_WEIGHTS, get_config
from database.db import DatabaseManager
from ui.laptop_workspace import DESKTOP_FEATURES, render_laptop_fullscreen, render_laptop_preview
from ui.robot_assistant import render_robot_assistant
from ui.styles import inject_styles, render_hero

SIDEBAR_MODES = [
    "AI Robot Assistant",
    "Laptop Desktop",
    *[f["key"] for f in DESKTOP_FEATURES],
]


def _get_db() -> DatabaseManager:
    cfg = get_config()
    existing: Optional[DatabaseManager] = st.session_state.get("db_manager")
    if existing is None or str(existing.db_path) != str(cfg.database_path):
        st.session_state["db_manager"] = DatabaseManager(cfg.database_path)
    return st.session_state["db_manager"]


def _open_laptop(feature_name: Optional[str] = None) -> None:
    st.session_state["workspace_mode"] = "laptop"
    st.session_state["laptop_active_feature"] = feature_name
    st.session_state["current_page"] = feature_name or "Laptop Desktop"


def _close_laptop() -> None:
    st.session_state["workspace_mode"] = "stage"
    st.session_state["laptop_active_feature"] = None
    st.session_state["current_page"] = "AI Robot Assistant"


def main() -> None:
    st.set_page_config(
        page_title="TinyFish Internship Finder",
        layout="wide",
        initial_sidebar_state="collapsed",
    )
    inject_styles()

    db = _get_db()
    cfg = get_config()

    if "workspace_mode" not in st.session_state:
        st.session_state["workspace_mode"] = "stage"
    if "laptop_active_feature" not in st.session_state:
        st.session_state["laptop_active_feature"] = None
    if "current_page" not in st.session_state:
        st.session_state["current_page"] = "AI Robot Assistant"
    if "scoring_weights" not in st.session_state:
        st.session_state["scoring_weights"] = dict(DEFAULT_SCORING_WEIGHTS)

    active_profile = db.get_active_profile()
    resume_analysis = db.get_latest_resume_analysis(active_profile.id) if active_profile else None

    # Synchronized Sidebar Navigation
    with st.sidebar:
        st.markdown("## TinyFish Internship Finder")
        st.caption("Workspace Navigation")

        current_sel = st.session_state["current_page"]
        if current_sel not in SIDEBAR_MODES:
            current_sel = "Laptop Desktop" if st.session_state["workspace_mode"] == "laptop" else "AI Robot Assistant"

        chosen = st.radio(
            "Workspace",
            options=SIDEBAR_MODES,
            index=SIDEBAR_MODES.index(current_sel),
            label_visibility="collapsed",
        )
        if chosen != current_sel:
            if chosen == "AI Robot Assistant":
                _close_laptop()
            elif chosen == "Laptop Desktop":
                _open_laptop(None)
            else:
                _open_laptop(chosen)
            st.rerun()

        st.divider()
        st.caption("System Status")
        tf_test_res = st.session_state.get("tinyfish_test_result")
        if not cfg.has_tinyfish_key:
            tf_label = "Key Missing"
        elif isinstance(tf_test_res, dict) and tf_test_res.get("ok"):
            tf_label = "Search Connected"
        elif isinstance(tf_test_res, dict) and not tf_test_res.get("ok"):
            tf_label = f"Error ({tf_test_res.get('error_category') or 'Failed'})"
        else:
            tf_label = "Configured (Unverified)"
        st.write(f"TinyFish API: {tf_label}")
        llm_test_res = st.session_state.get("llm_test_result")
        if not cfg.has_llm_key:
            llm_label = "Fallback (API Key Missing)"
        elif llm_test_res is not None and not llm_test_res.ok:
            llm_label = "Fallback (API Error)"
        elif llm_test_res is not None and llm_test_res.ok:
            llm_label = "Connected"
        else:
            llm_label = "Configured"
        st.write(f"LLM ({cfg.llm_provider}): {llm_label}")
        if not cfg.has_llm_key:
            st.caption("Set LLM_API_KEY (or GEMINI_API_KEY) in .env to enable Gemini enrichment.")
        st.write(f"Email Service: {'Ready' if cfg.has_email_config else 'Not Configured'}")
        st.write(f"Active Profile: {active_profile.profile_name if active_profile else 'Not created'}")

    if st.session_state["workspace_mode"] == "laptop":
        render_laptop_fullscreen(
            db=db,
            profile=active_profile,
            resume_analysis=resume_analysis,
            on_close_laptop=_close_laptop,
            on_select_feature=_open_laptop,
        )
    else:
        render_hero(
            "Your AI Internship Discovery Assistant",
            "Tell your AI assistant about your academic background, skills and career interests. "
            "Discover opportunities matched to your profile through live TinyFish research.",
        )
        col_robot, col_laptop = st.columns([1.4, 1], gap="large")
        with col_robot:
            render_robot_assistant(
                db=db,
                active_profile=active_profile,
                resume_analysis=resume_analysis,
                on_open_laptop=_open_laptop,
            )
        with col_laptop:
            render_laptop_preview(
                db=db,
                profile=active_profile,
                resume_analysis=resume_analysis,
                on_expand=_open_laptop,
            )


if __name__ == "__main__":
    main()
