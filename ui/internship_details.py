"""Detailed internship view with score breakdown, verification refresh, and gap inspection."""

from __future__ import annotations

from typing import Callable, Optional

import plotly.express as px
import streamlit as st

from config import get_config
from core.gap_analysis import analyze_single_internship_gap
from core.tinyagent_engine import TinyAgentEngine
from core.tinyfish_client import TinyFishClient
from core.verification import VerificationEngine
from database.db import DatabaseManager
from database.models import ResumeAnalysisResult, StudentProfile
from ui.styles import badge_html, render_hero


def render_internship_details(
    *,
    db: DatabaseManager,
    profile: Optional[StudentProfile],
    resume_analysis: Optional[ResumeAnalysisResult],
    on_navigate: Callable[[str], None],
) -> None:
    internships = db.list_internships(limit=250)
    if not internships:
        render_hero("Internship Details", "Inspect individual match rationale, eligibility, and gap breakdown.")
        st.info("No internships discovered yet.")
        return

    selected_id = st.session_state.get("selected_internship_id") or internships[0].id
    id_map = {x.id: x for x in internships}
    if selected_id not in id_map:
        selected_id = internships[0].id

    chosen_id = st.selectbox(
        "Select Internship to Inspect",
        options=list(id_map.keys()),
        index=list(id_map.keys()).index(selected_id),
        format_func=lambda i: f"{id_map[i].company}: {id_map[i].role_title} ({id_map[i].match_score}/100)",
    )
    st.session_state["selected_internship_id"] = chosen_id
    item = id_map[chosen_id]

    render_hero(f"{item.role_title}", f"{item.company} | {item.location} ({item.work_mode})")

    ver_var = {"Open": "open", "Closed": "closed"}.get(item.verification_status, "unverified")
    elig_var = "eligible" if item.eligibility_status == "Eligible" else "purple"
    st.markdown(
        badge_html(f"Match: {item.match_score}/100", "eligible")
        + badge_html(f"Status: {item.verification_status}", ver_var)
        + badge_html(f"Eligibility: {item.eligibility_status}", elig_var)
        + badge_html(f"Source: {item.source_type}", "neutral"),
        unsafe_allow_html=True,
    )

    a1, a2, a3, a4 = st.columns(4)
    with a1:
        if item.apply_url or item.source_url:
            st.link_button("Apply Now", item.apply_url or item.source_url, use_container_width=True)
    with a2:
        if item.preferred_source or item.source_url:
            st.link_button("Original Listing", item.preferred_source or item.source_url, use_container_width=True)
    with a3:
        if profile and st.button("Save & Track Application", use_container_width=True):
            db.save_internship_for_profile(profile.id, item.id)
            db.upsert_application(profile_id=profile.id, internship_id=item.id, status="Interested")
            st.success("Saved and added to Application Tracker!")
            st.rerun()
    with a4:
        cfg = get_config()
        if st.button("Re-verify Live via TinyAgent", disabled=not cfg.has_tinyfish_key, use_container_width=True):
            with st.spinner("Revisiting listing with TinyAgent..."):
                tf = TinyFishClient(config=cfg, db=db)
                verifier = VerificationEngine(TinyAgentEngine(tf), ttl_minutes=0)
                updated = verifier.verify_one(item, force=True)
                db.upsert_internships([updated])
                st.success(f"Verification complete: {updated.verification_status}. {updated.verification_notes}")
                st.rerun()

    st.divider()
    left, right = st.columns([1.2, 1])

    with left:
        st.subheader("Listing Details & Source Provenance")
        st.write(f"- **Duration:** {item.duration}")
        st.write(f"- **Stipend:** {item.stipend}")
        st.write(f"- **Posting Date:** {item.posting_date}")
        st.write(f"- **Deadline:** {item.deadline} ({item.deadline_type})")
        st.write(f"- **Eligibility Text:** {item.eligibility}")
        st.write(f"- **Degree Requirements:** {', '.join(item.degree_requirements) or 'Not stated'}")
        st.write(f"- **Graduation Year Requirements:** {', '.join(item.graduation_year_requirements) or 'Not stated'}")
        st.write(f"- **Retrieved At:** `{item.retrieved_at}` | **Last Verified:** `{item.last_verified_at}`")
        if item.verification_notes:
            st.caption(f"Verification note: {item.verification_notes}")

        if item.responsibilities:
            st.markdown("**Key Responsibilities:**")
            for resp in item.responsibilities:
                st.markdown(f"- {resp}")

        if item.description_excerpt:
            with st.expander("Extracted Job Description Excerpt"):
                st.write(item.description_excerpt)

        if item.all_source_urls:
            with st.expander("All Discovered Source URLs"):
                for u in item.all_source_urls:
                    st.write(f"- {u}")

    with right:
        st.subheader("Transparent Score Breakdown")
        if item.score_breakdown:
            labels = [k.replace("_", " ").title() for k in item.score_breakdown.keys()]
            vals = list(item.score_breakdown.values())
            fig = px.bar(
                x=vals,
                y=labels,
                orientation="h",
                labels={"x": "Points", "y": "Factor"},
                color_discrete_sequence=["#0f2942"],
            )
            fig.update_layout(height=320, showlegend=False, coloraxis_showscale=False, margin=dict(l=10, r=10, t=10, b=10))
            st.plotly_chart(fig, use_container_width=True)

        st.markdown(f"**Match Rationale:** {item.match_rationale}")
        if item.eligibility_reasons:
            st.markdown("**Eligibility Evaluation:**")
            for r in item.eligibility_reasons:
                st.markdown(f"- {r}")

        if profile:
            gap = analyze_single_internship_gap(profile, item, resume_analysis)
            rd = gap["readiness"]
            st.subheader(f"Internship Readiness: {rd['readiness_score']}/100")
            st.caption(rd["calculation_explanation"])
            st.write("**Demonstrated Skills Covered:**", ", ".join(gap["skills_demonstrated"]) or "None")
            st.write("**Partially Demonstrated / Needs Proof:**", ", ".join(gap["partially_demonstrated_skills"] + gap["skills_listed_without_evidence"]) or "None")
            st.write("**Missing Required Skills:**", ", ".join(gap["missing_required_skills"]) or "None")
            st.write("**Missing Preferred Skills:**", ", ".join(gap["missing_preferred_skills"]) or "None")

    if st.button("Back to Internship Results"):
        on_navigate("Internship Results")
        st.rerun()
