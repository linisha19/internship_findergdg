"""Page 9: Export & Reports (CSV, JSON, Resume Gap Report, Learning Roadmap, Saved & Tracker)."""

from __future__ import annotations

from typing import Optional

import streamlit as st

from core.gap_analysis import analyze_overall_skill_gaps, compute_gap_fingerprint
from core.learning_roadmap import LearningRoadmapGenerator
from database.db import DatabaseManager
from database.models import ResumeAnalysisResult, StudentProfile
from ui.styles import render_hero
from utils.exporters import (
    export_gap_report_markdown,
    export_records_to_csv,
    export_records_to_json,
    export_roadmap_markdown,
)


def render_exports_page(
    *,
    db: DatabaseManager,
    profile: Optional[StudentProfile],
    resume_analysis: Optional[ResumeAnalysisResult],
) -> None:
    render_hero(
        "Export & Reports",
        "Download discovered internships, saved opportunities, application tracking, skill gap reports, and learning roadmaps.",
    )

    internships = db.list_internships(limit=500)
    saved = db.list_saved_internships(profile.id) if profile else []
    apps = db.list_applications(profile.id) if profile else []
    profile_name = (profile.full_name or profile.profile_name) if profile else "Student"

    # 1. Discovered Internships Export
    st.subheader("1. Discovered Internships")
    canonical_records = [x.to_canonical_dict() for x in internships]
    if not canonical_records:
        st.info("No discovered internships available to export yet.")
    else:
        c1, c2 = st.columns(2)
        with c1:
            csv_data = export_records_to_csv(canonical_records)
            st.download_button(
                "Download Internships (CSV)",
                data=csv_data.encode("utf-8"),
                file_name="discovered_internships.csv",
                mime="text/csv",
                use_container_width=True,
            )
        with c2:
            json_data = export_records_to_json(canonical_records, metadata={"profile": profile_name})
            st.download_button(
                "Download Internships (JSON)",
                data=json_data.encode("utf-8"),
                file_name="discovered_internships.json",
                mime="application/json",
                use_container_width=True,
            )

    st.divider()
    # 2. Saved Internships & Application Tracker Exports
    col_s, col_a = st.columns(2)
    with col_s:
        st.subheader("2. Saved Internships")
        saved_records = [
            {
                "saved_at": s["saved_at"],
                "notes": s["saved_notes"],
                **s["internship"].to_canonical_dict(),
            }
            for s in saved
        ]
        if not saved_records:
            st.caption("No saved internships to export.")
        else:
            st.download_button(
                "Saved Internships (CSV)",
                data=export_records_to_csv(saved_records).encode("utf-8"),
                file_name="saved_internships.csv",
                mime="text/csv",
                use_container_width=True,
            )
            st.download_button(
                "Saved Internships (JSON)",
                data=export_records_to_json(saved_records).encode("utf-8"),
                file_name="saved_internships.json",
                mime="application/json",
                use_container_width=True,
            )

    with col_a:
        st.subheader("3. Application Tracker")
        app_records = [
            {
                "application_status": a["status"],
                "applied_date": a["applied_date"],
                "follow_up_date": a["follow_up_date"],
                "notes": a["notes"],
                "updated_at": a["updated_at"],
                "company": a["internship"].company,
                "role_title": a["internship"].role_title,
                "match_score": a["internship"].match_score,
                "deadline": a["internship"].deadline,
                "apply_url": a["internship"].apply_url,
            }
            for a in apps
        ]
        if not app_records:
            st.caption("No tracked applications to export.")
        else:
            st.download_button(
                "Application Tracker (CSV)",
                data=export_records_to_csv(app_records).encode("utf-8"),
                file_name="application_tracker.csv",
                mime="text/csv",
                use_container_width=True,
            )
            st.download_button(
                "Application Tracker (JSON)",
                data=export_records_to_json(app_records).encode("utf-8"),
                file_name="application_tracker.json",
                mime="application/json",
                use_container_width=True,
            )

    st.divider()
    # 4. Resume Gap & Learning Roadmap Reports
    col_g, col_r = st.columns(2)
    gap_report = None
    gap_fp = ""
    if profile and internships:
        gap_fp = compute_gap_fingerprint(profile, internships[:15], resume_analysis)
        gap_report = db.get_gap_analysis(profile.id, fingerprint=gap_fp) or analyze_overall_skill_gaps(
            profile, internships, resume_analysis
        )

    with col_g:
        st.subheader("4. Resume Gap Report")
        if not gap_report:
            st.caption("Requires an active profile and discovered internships.")
        else:
            md_gap = export_gap_report_markdown(gap_report, profile_name=profile_name)
            st.download_button(
                "Resume Gap Report (Markdown)",
                data=md_gap.encode("utf-8"),
                file_name="resume_gap_report.md",
                mime="text/markdown",
                use_container_width=True,
            )
            st.download_button(
                "Resume Gap Report (JSON)",
                data=export_records_to_json([gap_report]).encode("utf-8"),
                file_name="resume_gap_report.json",
                mime="application/json",
                use_container_width=True,
            )

    with col_r:
        st.subheader("5. Learning Roadmap Report")
        roadmap = db.get_learning_roadmap(profile.id, fingerprint=gap_fp or None) if profile else None
        if roadmap is None and profile and gap_report:
            roadmap = LearningRoadmapGenerator().generate(profile=profile, gap_report=gap_report)
        if not roadmap:
            st.caption("Requires skill gap analysis first.")
        else:
            md_road = export_roadmap_markdown(roadmap, profile_name=profile_name)
            st.download_button(
                "Learning Roadmap (Markdown)",
                data=md_road.encode("utf-8"),
                file_name="learning_roadmap.md",
                mime="text/markdown",
                use_container_width=True,
            )
            st.download_button(
                "Learning Roadmap (JSON)",
                data=export_records_to_json([roadmap]).encode("utf-8"),
                file_name="learning_roadmap.json",
                mime="application/json",
                use_container_width=True,
            )
