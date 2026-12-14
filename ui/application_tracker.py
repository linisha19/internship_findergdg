"""Page 8: Saved Internships & Application Tracker with full SQLite CRUD."""

from __future__ import annotations

from datetime import date
from typing import Callable, Optional

import pandas as pd
import streamlit as st

from config import APPLICATION_STATUSES
from database.db import DatabaseManager
from database.models import StudentProfile
from ui.saved_internships import render_saved_internships
from ui.styles import render_hero, render_kpi_card


def render_application_tracker(
    *,
    db: DatabaseManager,
    profile: Optional[StudentProfile],
    on_navigate: Callable[[str], None],
) -> None:
    render_hero(
        "Saved Internships & Application Tracker",
        "Manage saved opportunities, application stages, dates, follow-ups, and notes.",
    )

    if flash := st.session_state.pop("tracker_flash_msg", None):
        st.success(flash)

    if not profile:
        st.warning("Please create a Student Profile first.")
        return

    apps = db.list_applications(profile.id)
    tab_tracker, tab_saved = st.tabs([f"Application Tracker ({len(apps)})", "Saved Internships"])

    with tab_tracker:
        if not apps:
            st.info("Your Application Tracker is empty. Save internships from **Internship Results** to start tracking.")
        else:
            applied_cnt = sum(1 for a in apps if a["status"] in ("Applied", "Assessment", "Interview", "Offer Received"))
            interview_cnt = sum(1 for a in apps if a["status"] == "Interview")
            offer_cnt = sum(1 for a in apps if a["status"] == "Offer Received")

            k1, k2, k3, k4 = st.columns(4)
            with k1:
                render_kpi_card("Tracked Roles", len(apps))
            with k2:
                render_kpi_card("Applied+", applied_cnt)
            with k3:
                render_kpi_card("Interviews", interview_cnt)
            with k4:
                render_kpi_card("Offers Received", offer_cnt)

            st.markdown("")
            status_filter = st.multiselect("Filter by Status", options=APPLICATION_STATUSES, default=APPLICATION_STATUSES)

            for app_row in apps:
                if app_row["status"] not in status_filter:
                    continue
                item = app_row["internship"]
                with st.expander(
                    f"{item.company}: {item.role_title} | [{app_row['status']}] | Match {item.match_score}/100",
                    expanded=False,
                ):
                    with st.form(f"app_form_{item.id}"):
                        c1, c2, c3 = st.columns(3)
                        with c1:
                            new_status = st.selectbox(
                                "Application Status",
                                options=APPLICATION_STATUSES,
                                index=APPLICATION_STATUSES.index(app_row["status"])
                                if app_row["status"] in APPLICATION_STATUSES
                                else 0,
                            )
                        with c2:
                            applied_dt = st.text_input(
                                "Applied Date (YYYY-MM-DD)",
                                value=app_row["applied_date"],
                                placeholder=date.today().isoformat(),
                            )
                        with c3:
                            followup_dt = st.text_input(
                                "Follow-up Date (YYYY-MM-DD)",
                                value=app_row["follow_up_date"],
                                placeholder=date.today().isoformat(),
                            )
                        notes = st.text_area("Notes", value=app_row["notes"], height=75)

                        b1, b2, b3 = st.columns([1.5, 1, 1])
                        with b1:
                            save_btn = st.form_submit_button("Update Application", type="primary", use_container_width=True)
                        with b2:
                            rm_btn = st.form_submit_button("Delete Entry", use_container_width=True)
                        with b3:
                            if item.apply_url or item.source_url:
                                st.link_button("Open Listing", item.apply_url or item.source_url, use_container_width=True)

                        if save_btn:
                            db.upsert_application(
                                profile_id=profile.id,
                                internship_id=item.id,
                                status=new_status,
                                applied_date=applied_dt.strip(),
                                follow_up_date=followup_dt.strip(),
                                notes=notes.strip(),
                            )
                            st.session_state["tracker_flash_msg"] = f"Updated application for {item.role_title} ({new_status})."
                            st.rerun()
                        if rm_btn:
                            db.delete_application(profile.id, item.id)
                            db.remove_saved_internship(profile.id, item.id)
                            st.session_state["tracker_flash_msg"] = f"Removed {item.role_title} from tracker."
                            st.rerun()

            # Summary table view
            summary_rows = [
                {
                    "Company": a["internship"].company,
                    "Role": a["internship"].role_title,
                    "Status": a["status"],
                    "Match Score": a["internship"].match_score,
                    "Applied Date": a["applied_date"],
                    "Follow-up": a["follow_up_date"],
                    "Deadline": a["internship"].deadline,
                }
                for a in apps
            ]
            st.dataframe(pd.DataFrame(summary_rows), use_container_width=True, hide_index=True)

    with tab_saved:
        render_saved_internships(db=db, profile=profile, on_navigate=on_navigate)
