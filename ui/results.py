"""Page 5: Internship Results with comprehensive filters, sorting, pagination, and action buttons."""

from __future__ import annotations

import html
import math
import textwrap
from typing import Callable, List, Optional

import streamlit as st

from core.matching_engine import MatchingEngine
from core.ranking_engine import rank_internships
from database.db import DatabaseManager
from database.models import InternshipListing, ResumeAnalysisResult, StudentProfile
from ui.email_delivery import render_email_delivery_section
from ui.styles import badge_html, render_hero
from utils.exporters import export_records_to_csv


def _verification_display(status: str) -> tuple[str, str]:
    if status == "Open":
        return "Verified Open", "open"
    if status == "Closed":
        return "Closed", "closed"
    return "Unverified (Status Not Confirmed)", "unverified"


def render_results_page(
    *,
    db: DatabaseManager,
    profile: Optional[StudentProfile],
    resume_analysis: Optional[ResumeAnalysisResult],
    on_navigate: Callable[[str], None],
) -> None:
    render_hero(
        "Internship Results",
        "Ranked live opportunities with transparent match scores, eligibility checks, and source verification.",
    )

    listings = db.list_internships(limit=300)
    if not listings:
        st.info("No discovered internships yet. Run a live search in **Find Internships** or via the AI Robot first.")
        if st.button("Go to Find Internships", type="primary"):
            on_navigate("Find Internships")
            st.rerun()
        return

    top_bar_l, top_bar_m, top_bar_r = st.columns([2.0, 1.0, 1.2])
    with top_bar_l:
        st.caption("Opportunities marked Unverified have not been confirmed as active openings.")
    with top_bar_m:
        if st.button("Export Results", key="res_go_exports", use_container_width=True):
            on_navigate("Export & Reports")
            st.rerun()
    with top_bar_r:
        if profile and st.button("Recalculate Matches", key="res_recalc_btn", use_container_width=True):
            weights = st.session_state.get("scoring_weights")
            scorer = MatchingEngine(weights=weights)
            listings = scorer.score_all(profile, listings, resume_analysis=resume_analysis)
            db.upsert_internships(listings)
            st.success("Match scores updated.")
            st.rerun()

    # Filters
    with st.expander("Filters & Sorting", expanded=True):
        f1, f2, f3, f4 = st.columns(4)
        companies = sorted({x.company for x in listings if x.company})
        domains = sorted({d for x in listings for d in x.domain_tags})
        locations = sorted({x.location for x in listings if x.location})
        work_modes = sorted({x.work_mode for x in listings if x.work_mode})

        with f1:
            sel_companies = st.multiselect("Company", options=companies)
            role_query = st.text_input("Role keyword", placeholder="e.g., Security, AI, Backend")
        with f2:
            sel_domains = st.multiselect("Domain", options=domains)
            sel_locations = st.multiselect("Location", options=locations)
        with f3:
            sel_work_modes = st.multiselect("Work Mode", options=work_modes)
            sel_elig = st.multiselect(
                "Eligibility",
                options=["Eligible", "Potentially eligible", "Eligibility unclear", "Not eligible"],
            )
        with f4:
            sel_ver = st.multiselect("Verification Status", options=["Open", "Unverified", "Closed"])
            deadline_filter = st.selectbox("Deadline Type", options=["All", "Fixed Date", "Rolling", "Not stated"])

        f5, f6, f7, f8 = st.columns(4)
        with f5:
            min_score = st.slider("Minimum Match Score", min_value=0, max_value=100, value=0)
        with f6:
            dur_filter = st.text_input("Duration contains", placeholder="e.g., 3 months, 12 weeks")
        with f7:
            stipend_only = st.checkbox("Only show listings with stated stipend", value=False)
        with f8:
            sort_choice = st.selectbox(
                "Sort By",
                options=["highest_match", "most_recent", "nearest_deadline", "company_name"],
                format_func=lambda s: {
                    "highest_match": "Highest Match Score",
                    "most_recent": "Most Recent",
                    "nearest_deadline": "Nearest Deadline",
                    "company_name": "Company Name (A-Z)",
                }[s],
            )

    filtered: List[InternshipListing] = []
    for item in listings:
        if sel_companies and item.company not in sel_companies:
            continue
        if role_query.strip() and role_query.strip().lower() not in item.role_title.lower():
            continue
        if sel_domains and not (set(sel_domains) & set(item.domain_tags)):
            continue
        if sel_locations and item.location not in sel_locations:
            continue
        if sel_work_modes and item.work_mode not in sel_work_modes:
            continue
        if sel_elig and item.eligibility_status not in sel_elig:
            continue
        if sel_ver and item.verification_status not in sel_ver:
            continue
        if deadline_filter == "Fixed Date" and item.deadline_type != "Fixed":
            continue
        if deadline_filter == "Rolling" and item.deadline != "Rolling":
            continue
        if deadline_filter == "Not stated" and item.deadline != "Not stated":
            continue
        if item.match_score < min_score:
            continue
        if dur_filter.strip() and dur_filter.strip().lower() not in item.duration.lower():
            continue
        if stipend_only and item.stipend == "Not stated":
            continue
        filtered.append(item)

    ranked = rank_internships(filtered, profile=profile, sort_by=sort_choice)
    exp_l, exp_r = st.columns([2.5, 1])
    with exp_l:
        st.caption(f"Showing **{len(ranked)}** of **{len(listings)}** discovered internship(s).")
    with exp_r:
        if ranked:
            csv_bytes = export_records_to_csv([x.to_canonical_dict() for x in ranked]).encode("utf-8")
            st.download_button(
                "Download Filtered CSV",
                data=csv_bytes,
                file_name="filtered_internships.csv",
                mime="text/csv",
                use_container_width=True,
                key="res_quick_csv",
            )

    if not ranked:
        st.warning("No internships match your active filter combination. Try relaxing one or more filters.")
        return

    # Pagination
    page_size = 10
    total_pages = max(1, math.ceil(len(ranked) / page_size))
    page = 1
    if total_pages > 1:
        page = int(st.number_input("Page", min_value=1, max_value=total_pages, value=1, step=1))
    start_idx = (page - 1) * page_size
    page_items = ranked[start_idx : start_idx + page_size]

    saved_ids = {s["internship"].id for s in db.list_saved_internships(profile.id)} if profile else set()
    tracked_ids = {a["internship"].id for a in db.list_applications(profile.id)} if profile else set()

    for item in page_items:
        ver_label, ver_var = _verification_display(item.verification_status)
        elig_var = "eligible" if item.eligibility_status == "Eligible" else ("closed" if item.eligibility_status == "Not eligible" else "purple")

        badges = [
            badge_html(ver_label, ver_var),
            badge_html(item.eligibility_status, elig_var),
            badge_html(f"Source: {item.source_type} ({item.source_reliability})", "neutral"),
        ]
        if item.duration and item.duration != "Not stated":
            badges.append(badge_html(f"Duration: {item.duration}", "neutral"))
        if item.stipend and item.stipend != "Not stated":
            badges.append(badge_html(f"Stipend: {item.stipend}", "neutral"))
        if item.deadline and item.deadline != "Not stated":
            badges.append(badge_html(f"Deadline: {item.deadline}", "neutral"))

        req_skills_str = ", ".join(item.skills_required[:8])
        matched_str = ", ".join(item.matched_skills[:6]) or "None"
        missing_str = ", ".join(item.missing_skills[:6]) or "None"
        grad_req_str = ", ".join(item.graduation_year_requirements)
        desc_snippet = (item.description_excerpt or "").strip()
        if len(desc_snippet) > 260:
            desc_snippet = desc_snippet[:257].rstrip() + "..."

        extra_meta_lines = []
        if desc_snippet:
            extra_meta_lines.append(f'<div style="font-size:0.86rem; color:#334155; margin-bottom:0.35rem;">{html.escape(desc_snippet)}</div>')
        if req_skills_str:
            extra_meta_lines.append(f'<div style="font-size:0.84rem; margin-bottom:0.25rem;"><strong>Skills Required:</strong> {html.escape(req_skills_str)}</div>')
        if item.eligibility and item.eligibility != "Not stated":
            extra_meta_lines.append(f'<div style="font-size:0.84rem; margin-bottom:0.25rem;"><strong>Eligibility:</strong> {html.escape(item.eligibility)}</div>')
        if grad_req_str:
            extra_meta_lines.append(f'<div style="font-size:0.84rem; margin-bottom:0.25rem;"><strong>Graduation Years:</strong> {html.escape(grad_req_str)}</div>')

        st.markdown(
            textwrap.dedent(
                f"""
                <div class="tf-card">
                    <div class="tf-card-header">
                        <div>
                            <div class="tf-title">{html.escape(item.role_title)}</div>
                            <div class="tf-subtitle">{html.escape(item.company)} | {html.escape(item.location)} | {html.escape(item.work_mode)}</div>
                        </div>
                        <div class="tf-score-box">Match {item.match_score}/100</div>
                    </div>
                    <div style="margin-bottom: 0.55rem;">{''.join(badges)}</div>
                    {''.join(extra_meta_lines)}
                    <div style="font-size:0.88rem; margin-bottom:0.3rem;">
                        <strong>Why it matches:</strong> {html.escape(item.match_rationale or 'Scored against profile skills and role preferences.')}
                    </div>
                    <div style="font-size:0.84rem; opacity:0.92;">
                        <strong>Matched skills:</strong> {html.escape(matched_str)} &nbsp;|&nbsp;
                        <strong>Missing skills:</strong> {html.escape(missing_str)}
                    </div>
                    <div style="font-size:0.78rem; opacity:0.75; margin-top:0.35rem;">
                        Verified at: {html.escape(item.last_verified_at[:19] or item.retrieved_at[:19])} &nbsp;|&nbsp;
                        Confidence: {int(round(item.confidence * 100))}%
                    </div>
                </div>
                """
            ).strip(),
            unsafe_allow_html=True,
        )

        b1, b2, b3, b4, b5 = st.columns(5)
        with b1:
            apply_target = item.apply_url or item.preferred_source or item.source_url
            if apply_target:
                st.link_button("Apply Now", apply_target, use_container_width=True)
            else:
                st.button("Apply Link Unavailable", disabled=True, key=f"na_{item.id}", use_container_width=True)
        with b2:
            orig_target = item.preferred_source or item.source_url
            if orig_target:
                st.link_button("Original Source", orig_target, use_container_width=True)
        with b3:
            already_saved = item.id in saved_ids
            btn_lbl = "Saved" if already_saved else "Save Opportunity"
            if st.button(btn_lbl, key=f"save_{item.id}", disabled=already_saved or profile is None, use_container_width=True):
                if profile:
                    db.save_internship_for_profile(profile.id, item.id)
                    st.toast(f"Saved {item.role_title} at {item.company}")
                    st.rerun()
        with b4:
            already_tracked = item.id in tracked_ids
            trk_lbl = "In Tracker" if already_tracked else "Add to Tracker"
            if st.button(trk_lbl, key=f"trk_{item.id}", disabled=already_tracked or profile is None, use_container_width=True):
                if profile:
                    db.upsert_application(profile_id=profile.id, internship_id=item.id, status="To Apply")
                    st.toast(f"Added {item.role_title} to Application Tracker")
                    st.rerun()
        with b5:
            if st.button("View Details", key=f"det_{item.id}", use_container_width=True):
                st.session_state["selected_internship_id"] = item.id
                on_navigate("Internship Details")
                st.rerun()

    render_email_delivery_section(
        db=db,
        profile=profile,
        listings=ranked,
        resume_analysis=resume_analysis,
        key_prefix="results_email",
    )
