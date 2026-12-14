"""Main Streamlit entry point for TinyFish AI-Powered Internship Finder."""

from __future__ import annotations

import sys
from pathlib import Path

# Ensure project root is importable regardless of working directory when running `streamlit run app.py`.
PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import streamlit as st

from config import DEFAULT_SCORING_WEIGHTS, get_config
from database.db import DatabaseManager
from ui.application_tracker import render_application_tracker
from ui.dashboard import render_dashboard
from ui.exports import render_exports_page
from ui.internship_details import render_internship_details
from ui.learning_roadmap import render_learning_roadmap
from ui.profile import render_profile_page
from ui.results import render_results_page
from ui.resume_intelligence import render_resume_intelligence
from ui.search import render_search_page
from ui.search_monitor import render_search_monitor
from ui.settings import render_settings_page
from ui.skill_gap_dashboard import render_skill_gap_dashboard
from ui.styles import inject_styles

PAGES = [
    "Home Dashboard",
    "Student Profile",
    "Find Internships",
    "Live Search Monitor",
    "Internship Results",
    "Internship Details",
    "Resume Intelligence",
    "Skill Gap & Roadmap",
    "Application Tracker",
    "Export & Reports",
    "Settings & API Status",
]


def _get_db() -> DatabaseManager:
    cfg = get_config()
    if "db_manager" not in st.session_state:
        st.session_state["db_manager"] = DatabaseManager(cfg.database_path)
    return st.session_state["db_manager"]


def _navigate(page_name: str) -> None:
    if page_name in PAGES:
        st.session_state["current_page"] = page_name


def main() -> None:
    st.set_page_config(
        page_title="TinyFish AI Internship Finder",
        page_icon="🎯",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    inject_styles()

    db = _get_db()
    cfg = get_config()

    if "current_page" not in st.session_state:
        st.session_state["current_page"] = "Home Dashboard"
    if "scoring_weights" not in st.session_state:
        st.session_state["scoring_weights"] = dict(DEFAULT_SCORING_WEIGHTS)

    active_profile = db.get_active_profile()
    resume_analysis = db.get_latest_resume_analysis(active_profile.id) if active_profile else None

    # Sidebar Navigation & Live Status Summary
    with st.sidebar:
        st.markdown("## 🎯 TinyFish Finder")
        st.caption("Live AI Internship Intelligence")

        current_page = st.session_state["current_page"]
        if current_page not in PAGES:
            current_page = "Home Dashboard"

        chosen = st.radio(
            "Navigation",
            options=PAGES,
            index=PAGES.index(current_page),
            label_visibility="collapsed",
        )
        if chosen != current_page:
            st.session_state["current_page"] = chosen
            st.rerun()

        st.divider()
        st.caption("**System Status**")
        st.write(f"TinyFish API: {'🟢 Ready' if cfg.has_tinyfish_key else '🔴 Key Missing'}")
        st.write(f"LLM AI ({cfg.llm_provider}): {'🟢 Active' if cfg.has_llm_key else '🟡 Deterministic Fallback'}")
        if active_profile:
            st.write(f"Profile: **{active_profile.profile_name}**")
        else:
            st.write("Profile: _Not created yet_")

    page = st.session_state["current_page"]

    if page == "Home Dashboard":
        render_dashboard(db=db, profile=active_profile, resume_analysis=resume_analysis, on_navigate=_navigate)
    elif page == "Student Profile":
        render_profile_page(db=db, active_profile=active_profile)
    elif page == "Find Internships":
        render_search_page(db=db, profile=active_profile, resume_analysis=resume_analysis, on_navigate=_navigate)
    elif page == "Live Search Monitor":
        render_search_monitor(db=db)
    elif page == "Internship Results":
        render_results_page(db=db, profile=active_profile, resume_analysis=resume_analysis, on_navigate=_navigate)
    elif page == "Internship Details":
        render_internship_details(db=db, profile=active_profile, resume_analysis=resume_analysis, on_navigate=_navigate)
    elif page == "Resume Intelligence":
        render_resume_intelligence(db=db, profile=active_profile, resume_analysis=resume_analysis)
    elif page == "Skill Gap & Roadmap":
        tab_gap, tab_road = st.tabs(["Skill Gap & Readiness Dashboard", "Personalised Learning Roadmap"])
        with tab_gap:
            gap_report = render_skill_gap_dashboard(db=db, profile=active_profile, resume_analysis=resume_analysis)
        with tab_road:
            render_learning_roadmap(db=db, profile=active_profile, gap_report=gap_report)
    elif page == "Application Tracker":
        render_application_tracker(db=db, profile=active_profile, on_navigate=_navigate)
    elif page == "Export & Reports":
        render_exports_page(db=db, profile=active_profile, resume_analysis=resume_analysis)
    elif page == "Settings & API Status":
        render_settings_page(db=db)


if __name__ == "__main__":
    main()
