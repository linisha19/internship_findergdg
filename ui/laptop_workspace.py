"""Interactive Laptop preview and full-screen desktop OS workspace exposing all project features."""

from __future__ import annotations

import html
import textwrap
from typing import Callable, Dict, List, Optional

import streamlit as st

from config import get_config
from core.gap_analysis import analyze_overall_skill_gaps, compute_gap_fingerprint
from database.db import DatabaseManager
from database.models import ResumeAnalysisResult, StudentProfile
from ui.application_tracker import render_application_tracker
from ui.dashboard import render_dashboard
from ui.email_delivery import render_email_delivery_section
from ui.exports import render_exports_page
from ui.icons import get_feature_icon_svg
from ui.internship_details import render_internship_details
from ui.learning_roadmap import render_learning_roadmap
from ui.profile import render_profile_page
from ui.results import render_results_page
from ui.resume_intelligence import render_resume_intelligence
from ui.saved_internships import render_saved_internships
from ui.search import render_search_page
from ui.search_monitor import render_search_monitor
from ui.settings import render_settings_page
from ui.skill_gap_dashboard import render_skill_gap_dashboard
from ui.styles import render_hero

DESKTOP_FEATURES: List[Dict[str, str]] = [
    {
        "key": "Home Dashboard",
        "title": "Home Dashboard",
        "desc": "KPI summary, recent searches, and top discovered opportunities.",
    },
    {
        "key": "Student Profile",
        "title": "Student Profile",
        "desc": "Manage academic profile, skills, saved profiles, and comparisons.",
    },
    {
        "key": "Find Internships",
        "title": "Find Internships",
        "desc": "Run Discover For Me, Target Companies, or Hybrid TinyFish searches.",
    },
    {
        "key": "Live Search Monitor",
        "title": "Live Search Monitor",
        "desc": "Inspect 9-stage TinyFish execution progress, counts, and logs.",
    },
    {
        "key": "Internship Results",
        "title": "Internship Results",
        "desc": "Filter, sort, inspect, save, and apply to ranked internships.",
    },
    {
        "key": "Internship Details",
        "title": "Internship Details",
        "desc": "Score breakdown, eligibility rules, provenance, and live verification.",
    },
    {
        "key": "Resume Intelligence",
        "title": "Resume Intelligence",
        "desc": "Upload PDF/DOCX/TXT, classify skill evidence, and confirm profile.",
    },
    {
        "key": "Skill Gap Dashboard",
        "title": "Skill Gap Dashboard",
        "desc": "6 interactive Plotly visualisations and internship readiness metrics.",
    },
    {
        "key": "Learning Roadmap",
        "title": "Learning Roadmap",
        "desc": "Prioritised missing skills, portfolio projects, and estimated timelines.",
    },
    {
        "key": "Application Tracker",
        "title": "Application Tracker",
        "desc": "Manage saved internships, application statuses, dates, and notes.",
    },
    {
        "key": "Export & Reports",
        "title": "Export & Reports",
        "desc": "Download CSV, JSON, Resume Gap Reports, and Roadmap Markdown.",
    },
    {
        "key": "Settings & API Status",
        "title": "Settings & API Status",
        "desc": "Test TinyFish and LLM API connections, weights, and system logs.",
    },
]


def render_laptop_preview(
    *,
    db: DatabaseManager,
    profile: Optional[StudentProfile],
    resume_analysis: Optional[ResumeAnalysisResult],
    on_expand: Callable[[Optional[str]], None],
) -> None:
    """Render the modern silver interactive laptop positioned beside the robot."""
    cfg = get_config()
    internships = db.list_internships(limit=250)
    open_cnt = sum(1 for x in internships if x.verification_status == "Open")
    saved_cnt = len(db.list_saved_internships(profile.id)) if profile else 0
    apps_cnt = len(db.list_applications(profile.id)) if profile else 0

    if internships:
        top = internships[0]
        top_preview = (
            f'<div style="border-left:3px solid #0891b2; padding-left:0.6rem; margin-top:0.55rem; font-size:0.82rem;">'
            f'<strong>Top Match:</strong> {html.escape(top.role_title)} ({html.escape(top.company)}) '
            f'| Score: {top.match_score}/100 | {html.escape(top.verification_status)}'
            f"</div>"
        )
    else:
        top_preview = (
            '<div style="border-left:3px solid #cbd5e1; padding-left:0.6rem; margin-top:0.55rem; font-size:0.82rem; color:#475569;">'
            "Awaiting live TinyFish findings. Complete the assistant questions or open the laptop workstation."
            "</div>"
        )

    profile_summary = (
        f"{html.escape(profile.profile_name)} | {html.escape(profile.degree or 'Degree not set')}"
        if profile
        else "No profile saved yet"
    )

    tf_test_res = st.session_state.get("tinyfish_test_result")
    if not cfg.has_tinyfish_key:
        tf_badge_txt = "KEY MISSING"
    elif isinstance(tf_test_res, dict) and tf_test_res.get("ok"):
        tf_badge_txt = "CONNECTED"
    elif isinstance(tf_test_res, dict) and not tf_test_res.get("ok"):
        tf_badge_txt = "AUTH ERROR"
    else:
        tf_badge_txt = "CONFIGURED"

    st.markdown(
        textwrap.dedent(
            f"""
            <div class="tf-laptop-preview">
                <div class="tf-laptop-bezel-top">
                    <span><span class="tf-laptop-cam"></span>TINYFISH WORKSTATION</span>
                    <span style="color:#0f2942;">TinyFish: {tf_badge_txt}</span>
                </div>
                <div class="tf-laptop-screen-mini">
                    <div class="tf-laptop-screen-topbar">
                        <span>Internship Finder OS</span>
                        <span style="font-size:0.74rem; color:#cffafe;">12 MODULES</span>
                    </div>
                    <div style="font-size:0.78rem; color:#475569; margin-bottom:0.45rem;">
                        Profile: <strong>{profile_summary}</strong>
                    </div>
                    <div style="display:grid; grid-template-columns:1fr 1fr; gap:0.5rem; margin-top:0.5rem;">
                        <div style="border:1px solid #cbd5e1; border-top:2px solid #0f2942; padding:0.45rem; background:#f8fafc;">
                            <div style="font-size:0.7rem; color:#64748b;">DISCOVERED</div>
                            <div style="font-size:1.15rem; font-weight:700; color:#0f2942;">{len(internships)}</div>
                        </div>
                        <div style="border:1px solid #cbd5e1; border-top:2px solid #0891b2; padding:0.45rem; background:#f8fafc;">
                            <div style="font-size:0.7rem; color:#64748b;">VERIFIED OPEN</div>
                            <div style="font-size:1.15rem; font-weight:700; color:#0f2942;">{open_cnt}</div>
                        </div>
                        <div style="border:1px solid #cbd5e1; border-top:2px solid #0f2942; padding:0.45rem; background:#f8fafc;">
                            <div style="font-size:0.7rem; color:#64748b;">SAVED</div>
                            <div style="font-size:1.15rem; font-weight:700; color:#0f2942;">{saved_cnt}</div>
                        </div>
                        <div style="border:1px solid #cbd5e1; border-top:2px solid #0891b2; padding:0.45rem; background:#f8fafc;">
                            <div style="font-size:0.7rem; color:#64748b;">TRACKED APPS</div>
                            <div style="font-size:1.15rem; font-weight:700; color:#0f2942;">{apps_cnt}</div>
                        </div>
                    </div>
                    {top_preview}
                </div>
            </div>
            <div class="tf-laptop-hinge"></div>
            <div class="tf-laptop-base"><div class="tf-laptop-notch"></div></div>
            """
        ).strip(),
        unsafe_allow_html=True,
    )

    if st.button("Open Full-Screen Laptop Dashboard", type="primary", key="laptop_expand_btn", use_container_width=True):
        on_expand(None)
        st.rerun()

    st.caption("Quick Launch Modules:")
    q1, q2 = st.columns(2)
    with q1:
        if st.button("Internship Results", key="laptop_quick_res", use_container_width=True):
            on_expand("Internship Results")
            st.rerun()
        if st.button("Skill Gap Dashboard", key="laptop_quick_gap", use_container_width=True):
            on_expand("Skill Gap Dashboard")
            st.rerun()
        if st.button("Saved Internships", key="laptop_quick_saved", use_container_width=True):
            on_expand("Saved Internships")
            st.rerun()
    with q2:
        if st.button("Resume Intelligence", key="laptop_quick_res_int", use_container_width=True):
            on_expand("Resume Intelligence")
            st.rerun()
        if st.button("Settings & API Status", key="laptop_quick_set", use_container_width=True):
            on_expand("Settings & API Status")
            st.rerun()
        if st.button("Home Dashboard", key="laptop_quick_home", use_container_width=True):
            on_expand("Home Dashboard")
            st.rerun()


def _render_active_module(
    *,
    active_feature: str,
    db: DatabaseManager,
    profile: Optional[StudentProfile],
    resume_analysis: Optional[ResumeAnalysisResult],
    internships: list,
    on_navigate: Callable[[str], None],
) -> None:
    if active_feature == "Home Dashboard":
        render_dashboard(db=db, profile=profile, resume_analysis=resume_analysis, on_navigate=on_navigate)
    elif active_feature == "Student Profile":
        render_profile_page(db=db, active_profile=profile)
    elif active_feature == "Find Internships":
        render_search_page(db=db, profile=profile, resume_analysis=resume_analysis, on_navigate=on_navigate)
    elif active_feature == "Live Search Monitor":
        render_search_monitor(db=db)
    elif active_feature == "Internship Results":
        render_results_page(db=db, profile=profile, resume_analysis=resume_analysis, on_navigate=on_navigate)
    elif active_feature == "Internship Details":
        render_internship_details(db=db, profile=profile, resume_analysis=resume_analysis, on_navigate=on_navigate)
    elif active_feature == "Resume Intelligence":
        render_resume_intelligence(db=db, profile=profile, resume_analysis=resume_analysis)
    elif active_feature == "Skill Gap Dashboard":
        render_skill_gap_dashboard(db=db, profile=profile, resume_analysis=resume_analysis)
    elif active_feature == "Learning Roadmap":
        gap_report = None
        if profile and internships:
            fp = compute_gap_fingerprint(profile, internships[:15], resume_analysis)
            gap_report = db.get_gap_analysis(profile.id, fingerprint=fp)
            if gap_report is None:
                gap_report = analyze_overall_skill_gaps(profile, internships, resume_analysis, top_n=15)
                db.save_gap_analysis(profile.id, fp, gap_report)
        render_learning_roadmap(db=db, profile=profile, gap_report=gap_report)
    elif active_feature == "Application Tracker":
        render_application_tracker(db=db, profile=profile, on_navigate=on_navigate)
    elif active_feature == "Saved Internships":
        render_hero(
            "Saved Internships",
            "Review shortlisted opportunities saved from TinyFish discovery and open official applications.",
        )
        render_saved_internships(db=db, profile=profile, on_navigate=on_navigate)
    elif active_feature == "Export & Reports":
        render_exports_page(db=db, profile=profile, resume_analysis=resume_analysis)
    elif active_feature == "Settings & API Status":
        render_settings_page(db=db)


def render_laptop_fullscreen(
    *,
    db: DatabaseManager,
    profile: Optional[StudentProfile],
    resume_analysis: Optional[ResumeAnalysisResult],
    on_close_laptop: Callable[[], None],
    on_select_feature: Callable[[Optional[str]], None],
) -> None:
    """Render the expanded full-screen desktop environment housing all 12 project features."""
    cfg = get_config()
    active_feature: Optional[str] = st.session_state.get("laptop_active_feature")
    internships = db.list_internships(limit=250)
    open_cnt = sum(1 for x in internships if x.verification_status == "Open")
    saved_cnt = len(db.list_saved_internships(profile.id)) if profile else 0
    apps_cnt = len(db.list_applications(profile.id)) if profile else 0

    breadcrumb = f"Desktop / {active_feature}" if active_feature else "Desktop / All Modules"
    profile_badge = (
        f"{html.escape(profile.profile_name)} ({html.escape(profile.degree or 'Degree not set')})"
        if profile
        else "No active profile"
    )
    llm_test_res = st.session_state.get("llm_test_result")
    if not cfg.has_llm_key:
        llm_badge = "Fallback (Key Missing)"
    elif llm_test_res is not None and not llm_test_res.ok:
        llm_badge = "Fallback (API Error)"
    elif llm_test_res is not None and llm_test_res.ok:
        llm_badge = "Connected"
    else:
        llm_badge = "Configured"

    st.markdown(
        textwrap.dedent(
            f"""
            <div class="tf-desktop-shell">
                <div class="tf-desktop-taskbar">
                    <div style="font-weight:700; font-size:0.98rem; letter-spacing:0.02em;">
                        TINYFISH INTERNSHIP WORKSTATION | {html.escape(breadcrumb)}
                    </div>
                    <div style="font-size:0.82rem; color:#cffafe;">
                        TinyFish: {'Connected' if cfg.has_tinyfish_key else 'Key Missing'} |
                        LLM ({html.escape(cfg.llm_provider)}): {html.escape(llm_badge)} |
                        Email: {'Ready' if cfg.has_email_config else 'Not Configured'}
                    </div>
                </div>
                <div class="tf-desktop-status-bar">
                    <div><strong>Profile:</strong> {profile_badge}</div>
                    <div>
                        <strong>Discovered:</strong> {len(internships)} |
                        <strong>Verified Open:</strong> {open_cnt} |
                        <strong>Saved:</strong> {saved_cnt} |
                        <strong>Tracked:</strong> {apps_cnt}
                    </div>
                </div>
            </div>
            """
        ).strip(),
        unsafe_allow_html=True,
    )

    nav1, nav2, nav3, nav4 = st.columns([1.15, 1.3, 1.05, 2.0])
    with nav1:
        if active_feature:
            if st.button("Back to Laptop Desktop", key="lt_back_desktop", use_container_width=True):
                on_select_feature(None)
                st.rerun()
        else:
            st.button("Laptop Desktop Active", disabled=True, key="lt_at_desktop", use_container_width=True)
    with nav2:
        if st.button("Return to AI Robot Assistant", key="lt_return_robot", use_container_width=True):
            on_close_laptop()
            st.rerun()
    with nav3:
        if st.button(f"Saved ({saved_cnt})", key="lt_open_saved", use_container_width=True):
            on_select_feature("Saved Internships")
            st.rerun()
    with nav4:
        feature_keys = [f["key"] for f in DESKTOP_FEATURES] + ["Saved Internships"]
        quick_opts = ["Desktop Overview", *feature_keys]
        expected_sel = active_feature if active_feature in feature_keys else "Desktop Overview"
        if st.session_state.get("_lt_synced_feature") != expected_sel:
            st.session_state["lt_module_switcher"] = expected_sel
            st.session_state["_lt_synced_feature"] = expected_sel

        def _on_module_switch() -> None:
            choice = st.session_state.get("lt_module_switcher", "Desktop Overview")
            target = None if choice == "Desktop Overview" else choice
            st.session_state["_lt_synced_feature"] = choice
            on_select_feature(target)

        st.selectbox(
            "Switch Module",
            options=quick_opts,
            label_visibility="collapsed",
            key="lt_module_switcher",
            on_change=_on_module_switch,
        )

    st.divider()

    # Desktop Icon Grid View
    if not active_feature:
        st.subheader("System Modules")
        cols_per_row = 3
        for row_start in range(0, len(DESKTOP_FEATURES), cols_per_row):
            row_items = DESKTOP_FEATURES[row_start : row_start + cols_per_row]
            cols = st.columns(cols_per_row)
            for col, feat in zip(cols, row_items):
                with col:
                    icon_svg = get_feature_icon_svg(feat["key"], size=26)
                    st.markdown(
                        f'<div class="tf-desktop-tile">'
                        f'<div>{icon_svg}</div>'
                        f'<div class="tf-desktop-tile-title">{html.escape(feat["title"])}</div>'
                        f'<div class="tf-desktop-tile-desc">{html.escape(feat["desc"])}</div>'
                        f'</div>',
                        unsafe_allow_html=True,
                    )
                    if st.button(f"Open {feat['title']}", key=f"open_feat_{feat['key']}", use_container_width=True):
                        on_select_feature(feat["key"])
                        st.rerun()

        if internships:
            render_email_delivery_section(
                db=db,
                profile=profile,
                listings=internships,
                resume_analysis=resume_analysis,
                key_prefix="desktop_email",
            )
        return

    # Active module view with persistent Desktop Module Rail on the left
    def _nav_inside_laptop(target_name: str) -> None:
        mapped = "Skill Gap Dashboard" if target_name == "Skill Gap & Roadmap" else target_name
        on_select_feature(mapped)

    rail_col, main_col = st.columns([0.24, 0.76], gap="medium")
    with rail_col:
        st.caption("Workstation Modules")
        for feat in DESKTOP_FEATURES:
            is_cur = active_feature == feat["key"]
            btn_type = "primary" if is_cur else "secondary"
            if st.button(
                feat["title"],
                key=f"rail_{feat['key']}",
                type=btn_type,
                use_container_width=True,
            ):
                on_select_feature(feat["key"])
                st.rerun()
        if st.button(
            f"Saved Internships ({saved_cnt})",
            key="rail_Saved Internships",
            type="primary" if active_feature == "Saved Internships" else "secondary",
            use_container_width=True,
        ):
            on_select_feature("Saved Internships")
            st.rerun()

    with main_col:
        _render_active_module(
            active_feature=active_feature,
            db=db,
            profile=profile,
            resume_analysis=resume_analysis,
            internships=internships,
            on_navigate=_nav_inside_laptop,
        )
