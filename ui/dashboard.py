"""Page 1: Home Dashboard displaying real live statistics, recent searches, and readiness summary."""

from __future__ import annotations

import html
from typing import Callable, Optional

import streamlit as st

from core.gap_analysis import analyze_overall_skill_gaps, compute_gap_fingerprint
from database.db import DatabaseManager
from database.models import ResumeAnalysisResult, StudentProfile
from ui.styles import badge_html, render_hero, render_kpi_card


def render_dashboard(
    *,
    db: DatabaseManager,
    profile: Optional[StudentProfile],
    resume_analysis: Optional[ResumeAnalysisResult],
    on_navigate: Callable[[str], None],
) -> None:
    render_hero(
        "TinyFish AI Internship Finder",
        "Live web discovery, resume intelligence, eligibility verification, and personalised skill roadmaps.",
    )

    internships = db.list_internships(limit=250)
    verified_open = [x for x in internships if x.verification_status == "Open"]
    saved = db.list_saved_internships(profile.id) if profile else []
    apps = db.list_applications(profile.id) if profile else []
    searches = db.list_search_history(profile.id if profile else None, limit=5)

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        render_kpi_card("Discovered Internships", len(internships))
    with c2:
        render_kpi_card("Verified Open", len(verified_open))
    with c3:
        render_kpi_card("Saved Opportunities", len(saved))
    with c4:
        render_kpi_card("Applications Tracked", len(apps))

    st.markdown("")
    cta1, cta2, cta3, cta4 = st.columns([1.2, 1, 1, 1])
    with cta1:
        if st.button("Start Live Internship Search", type="primary", use_container_width=True):
            on_navigate("Find Internships")
            st.rerun()
    with cta2:
        if st.button("Update Student Profile", use_container_width=True):
            on_navigate("Student Profile")
            st.rerun()
    with cta3:
        if st.button("Upload / Analyse Resume", use_container_width=True):
            on_navigate("Resume Intelligence")
            st.rerun()
    with cta4:
        if st.button("Saved Internships", use_container_width=True):
            on_navigate("Saved Internships")
            st.rerun()

    st.divider()
    left, right = st.columns([1.35, 1])

    with left:
        st.subheader("Top Matches & Recently Discovered")
        if not internships:
            st.info("No internships discovered yet. Configure your Student Profile and launch a live search via TinyFish.")
        else:
            for item in internships[:5]:
                ver_label = (
                    "Verified Open"
                    if item.verification_status == "Open"
                    else ("Closed" if item.verification_status == "Closed" else "Unverified")
                )
                ver_var = {"Open": "open", "Closed": "closed"}.get(item.verification_status, "unverified")
                elig_var = "eligible" if item.eligibility_status == "Eligible" else "purple"
                st.markdown(
                    f"""
                    <div class="tf-card">
                        <div class="tf-card-header">
                            <div>
                                <div class="tf-title">{html.escape(item.role_title)}</div>
                                <div class="tf-subtitle">{html.escape(item.company)} | {html.escape(item.location)} ({html.escape(item.work_mode)})</div>
                            </div>
                            <div class="tf-score-box">{item.match_score}/100</div>
                        </div>
                        {badge_html(ver_label, ver_var)}
                        {badge_html(item.eligibility_status, elig_var)}
                        {badge_html(item.source_type, "neutral")}
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            if st.button("View All Internship Results", use_container_width=True):
                on_navigate("Internship Results")
                st.rerun()

    with right:
        st.subheader("Resume & Readiness Summary")
        if not profile:
            st.warning("No active student profile found. Create a profile to unlock matching and gap analysis.")
        else:
            st.write(f"**Active Profile:** {profile.profile_name} ({profile.degree or 'Degree not set'})")
            st.write(f"**Listed Skills:** {len(profile.skills)}")
            if resume_analysis:
                demo_cnt = sum(1 for c in resume_analysis.classified_skills if c.evidence_status == "demonstrated")
                st.write(
                    f"**Resume:** `{resume_analysis.filename}` "
                    f"({'Confirmed' if resume_analysis.confirmed_by_user else 'Awaiting confirmation'})"
                )
                st.write(f"**Demonstrated Skills:** {demo_cnt} / {len(resume_analysis.classified_skills)}")
            else:
                st.caption("No resume uploaded yet. Upload a PDF/DOCX/TXT resume for evidence-based skill proof.")

            if internships:
                fp = compute_gap_fingerprint(profile, internships[:15], resume_analysis)
                gap = db.get_gap_analysis(profile.id, fingerprint=fp)
                if gap is None:
                    gap = analyze_overall_skill_gaps(profile, internships, resume_analysis, top_n=15)
                    db.save_gap_analysis(profile.id, fp, gap)
                st.write(
                    f"**High-Priority Gaps:** {', '.join(gap['high_priority_missing'][:5]) or 'None detected'}"
                )
                g_l, g_r = st.columns(2)
                with g_l:
                    if st.button("Skill Gap Dashboard", use_container_width=True):
                        on_navigate("Skill Gap Dashboard")
                        st.rerun()
                with g_r:
                    if st.button("Learning Roadmap", use_container_width=True):
                        on_navigate("Learning Roadmap")
                        st.rerun()

        st.subheader("Recent Live Searches")
        if not searches:
            st.caption("No live searches recorded yet.")
        else:
            for sr in searches:
                st.markdown(
                    f"- **{sr.search_mode.title()}** | {sr.opportunities_discovered} found "
                    f"| Tasks: {sr.tasks_succeeded}/{sr.tasks_submitted} | `{sr.created_at[:19]}`"
                )
