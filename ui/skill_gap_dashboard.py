"""Page 7A: Skill Gap & Internship Readiness Dashboard with 6 interactive Plotly visualisations."""

from __future__ import annotations

from typing import Optional

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from core.gap_analysis import (
    analyze_overall_skill_gaps,
    analyze_single_internship_gap,
    compute_gap_fingerprint,
)
from database.db import DatabaseManager
from database.models import ResumeAnalysisResult, StudentProfile
from ui.styles import render_hero, render_kpi_card


def render_skill_gap_dashboard(
    *,
    db: DatabaseManager,
    profile: Optional[StudentProfile],
    resume_analysis: Optional[ResumeAnalysisResult],
) -> Optional[dict]:
    render_hero(
        "Skill Gap & Readiness Dashboard",
        "Continuous skill gap intelligence, readiness scoring, and industry demand charts from live job descriptions.",
    )

    if not profile:
        st.warning("Create a Student Profile first to compute skill gaps.")
        return None

    internships = db.list_internships(limit=100)
    if not internships:
        st.info("No discovered internships yet. Run a live search in **Find Internships** so gap analysis uses real job descriptions.")
        return None

    # Continuous update check: invalidate stale report when profile, resume, domain, or listings change
    fp = compute_gap_fingerprint(profile, internships[:15], resume_analysis)
    gap_report = db.get_gap_analysis(profile.id, fingerprint=fp)
    if gap_report is None:
        gap_report = analyze_overall_skill_gaps(profile, internships, resume_analysis, top_n=15)
        db.save_gap_analysis(profile.id, fp, gap_report)

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        render_kpi_card("Demonstrated Skills", len(gap_report["possessed_skills"]))
    with c2:
        render_kpi_card("Needs Proof / Partial", len(gap_report["skills_to_improve"]))
    with c3:
        render_kpi_card("High-Priority Missing", len(gap_report["high_priority_missing"]))
    with c4:
        render_kpi_card("Internships Analysed", gap_report["internships_analysed"])

    st.markdown("")
    inv1, inv2, inv3 = st.columns(3)
    with inv1:
        st.success("**Skills Already Demonstrated**\n\n" + (", ".join(gap_report["possessed_skills"]) or "None confirmed with project proof yet"))
    with inv2:
        st.warning("**Skills to Improve / Add Proof**\n\n" + (", ".join(gap_report["skills_to_improve"]) or "None"))
    with inv3:
        st.error("**High-Priority Missing Skills**\n\n" + (", ".join(gap_report["high_priority_missing"]) or "None"))

    if gap_report.get("unlock_skills"):
        st.info(
            "**Skills That Unlock Additional Opportunities:** "
            + " | ".join(
                f"{u['skill']} (+{u['opportunities_unlocked']} roles, {u['priority']})"
                for u in gap_report["unlock_skills"][:6]
            )
        )

    st.divider()
    st.subheader("Interactive Skill & Readiness Visualisations")

    # Row 1: Chart 1 (Possessed vs Missing) & Chart 2 (Most Frequently Requested Skills)
    ch1, ch2 = st.columns(2)
    with ch1:
        counts_df = pd.DataFrame(
            {
                "Category": [
                    "Demonstrated",
                    "Needs Proof / Partial",
                    "High Priority Missing",
                    "Medium Priority Missing",
                    "Low Priority Missing",
                ],
                "Count": [
                    len(gap_report["possessed_skills"]),
                    len(gap_report["skills_to_improve"]),
                    len(gap_report["high_priority_missing"]),
                    len(gap_report["medium_priority_missing"]),
                    len(gap_report["low_priority_missing"]),
                ],
            }
        )
        fig1 = px.bar(
            counts_df,
            x="Category",
            y="Count",
            color="Category",
            title="1. Possessed vs Missing Skills",
            color_discrete_sequence=["#0f2942", "#1e40af", "#334155", "#64748b", "#94a3b8"],
        )
        fig1.update_layout(showlegend=False, height=340)
        st.plotly_chart(fig1, use_container_width=True)

    with ch2:
        req_list = gap_report.get("most_requested_skills", [])[:12]
        if req_list:
            req_df = pd.DataFrame(req_list)
            fig2 = px.bar(
                req_df,
                x="total_requests",
                y="skill",
                orientation="h",
                color="student_status",
                title="2. Most Frequently Requested Industry Skills",
                labels={"total_requests": "Internships Requesting", "skill": "Skill"},
                color_discrete_map={
                    "demonstrated": "#0f2942",
                    "partially_demonstrated": "#1e40af",
                    "listed_without_evidence": "#64748b",
                    "not_found": "#cbd5e1",
                },
            )
            fig2.update_layout(height=340, yaxis=dict(autorange="reversed"))
            st.plotly_chart(fig2, use_container_width=True)

    # Row 2: Chart 3 (Skill Gap Distribution) & Chart 4 (Internship Readiness Comparison)
    ch3, ch4 = st.columns(2)
    with ch3:
        gaps_df = pd.DataFrame(gap_report.get("prioritised_gaps", []))
        if not gaps_df.empty:
            dist_df = gaps_df.groupby(["category", "priority"]).size().reset_index(name="count")
            fig3 = px.bar(
                dist_df,
                x="category",
                y="count",
                color="priority",
                barmode="stack",
                title="3. Skill Gap Distribution by Priority & Category",
                labels={"category": "Skill Category", "count": "Missing Skills"},
                color_discrete_map={"HIGH": "#0f2942", "MEDIUM": "#1e40af", "LOW": "#94a3b8"},
            )
            fig3.update_layout(height=350)
            st.plotly_chart(fig3, use_container_width=True)
        else:
            st.info("No missing skill gaps found to chart.")

    with ch4:
        rd_list = gap_report.get("readiness_summaries", [])[:10]
        if rd_list:
            rd_df = pd.DataFrame(rd_list)
            rd_df["label"] = rd_df["company"] + ": " + rd_df["role_title"].str.slice(0, 26)
            fig4 = px.bar(
                rd_df,
                x="readiness_score",
                y="label",
                orientation="h",
                color="eligibility_status",
                title="4. Internship Technical Readiness Comparison (0 to 100)",
                labels={"readiness_score": "Readiness Score", "label": "Internship"},
                range_x=[0, 100],
                color_discrete_sequence=["#0f2942", "#1e40af", "#64748b", "#94a3b8"],
            )
            fig4.update_layout(height=350, yaxis=dict(autorange="reversed"))
            st.plotly_chart(fig4, use_container_width=True)

    # Row 3: Chart 5 (Learning Priority Distribution) & Chart 6 (Skill Requirements Matrix Across Selected Internships)
    ch5, ch6 = st.columns(2)
    with ch5:
        if not gaps_df.empty:
            prio_counts = gaps_df["priority"].value_counts().reset_index()
            prio_counts.columns = ["Priority", "Skills"]
            fig5 = px.bar(
                prio_counts,
                x="Priority",
                y="Skills",
                color="Priority",
                title="5. Learning Priority Distribution",
                color_discrete_map={"HIGH": "#0f2942", "MEDIUM": "#1e40af", "LOW": "#94a3b8"},
            )
            fig5.update_layout(height=340, showlegend=False)
            st.plotly_chart(fig5, use_container_width=True)

    with ch6:
        top_internships = internships[:8]
        top_skills = [r["skill"] for r in req_list[:10]]
        if top_internships and top_skills:
            z_rows = []
            y_labels = []
            for it in top_internships:
                y_labels.append(f"{it.company[:14]}: {it.role_title[:20]}")
                req_set = {s.lower() for s in it.skills_required}
                pref_set = {s.lower() for s in it.preferred_skills}
                row_vals = []
                for sk in top_skills:
                    sl = sk.lower()
                    if sl in req_set:
                        row_vals.append(2)
                    elif sl in pref_set:
                        row_vals.append(1)
                    else:
                        row_vals.append(0)
                z_rows.append(row_vals)
            fig6 = go.Figure(
                data=go.Heatmap(
                    z=z_rows,
                    x=top_skills,
                    y=y_labels,
                    colorscale=[[0, "#e2e8f0"], [0.5, "#1e40af"], [1, "#0f2942"]],
                    showscale=False,
                    hovertemplate="Internship: %{y}<br>Skill: %{x}<br>Level (2=Req,1=Pref,0=None): %{z}<extra></extra>",
                )
            )
            fig6.update_layout(title="6. Skill Requirements Across Selected Internships", height=340)
            st.plotly_chart(fig6, use_container_width=True)

    st.divider()
    st.subheader("Internship-Specific Gap & Readiness Inspector")
    id_map = {x.id: x for x in internships[:25]}
    chosen_id = st.selectbox(
        "Select an Internship to Inspect Individual Gaps",
        options=list(id_map.keys()),
        format_func=lambda i: f"{id_map[i].company}: {id_map[i].role_title}",
    )
    single_gap = analyze_single_internship_gap(profile, id_map[chosen_id], resume_analysis)
    rd = single_gap["readiness"]
    g1, g2, g3 = st.columns(3)
    g1.metric("Technical Readiness", f"{rd['readiness_score']}/100")
    g2.metric("Required Skills Covered", f"{len(rd['required_skills_covered'])}/{rd['required_skills_total']}")
    g3.metric("Educational Eligibility", rd["eligibility_status"])
    st.caption(rd["calculation_explanation"])

    d1, d2 = st.columns(2)
    with d1:
        st.write("**Demonstrated:**", ", ".join(single_gap["skills_demonstrated"]) or "None")
        st.write("**Partially Demonstrated / Listed Only:**", ", ".join(single_gap["partially_demonstrated_skills"] + single_gap["skills_listed_without_evidence"]) or "None")
    with d2:
        st.write("**Missing Required Skills:**", ", ".join(single_gap["missing_required_skills"]) or "None")
        st.write("**Missing Preferred Skills:**", ", ".join(single_gap["missing_preferred_skills"]) or "None")
        st.write("**Missing Tools:**", ", ".join(single_gap["missing_tools"]) or "None")

    return gap_report
