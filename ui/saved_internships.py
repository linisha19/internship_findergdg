"""Saved Internships sub-view persisted in SQLite."""

from __future__ import annotations

from typing import Callable, Optional

import streamlit as st

from database.db import DatabaseManager
from database.models import StudentProfile


def render_saved_internships(
    *,
    db: DatabaseManager,
    profile: Optional[StudentProfile],
    on_navigate: Callable[[str], None],
) -> None:
    if not profile:
        st.warning("Create a Student Profile to save internships.")
        return

    saved_rows = db.list_saved_internships(profile.id)
    if not saved_rows:
        st.info("No saved internships yet. Save promising roles from **Internship Results**.")
        return

    for row in saved_rows:
        item = row["internship"]
        with st.container(border=True):
            c1, c2, c3, c4 = st.columns([2.5, 1, 1, 1])
            with c1:
                st.markdown(f"**{item.role_title}** — {item.company}")
                st.caption(
                    f"{item.location} ({item.work_mode}) | Match: {item.match_score}/100 | "
                    f"Status: {item.verification_status} | Saved: `{row['saved_at'][:10]}`"
                )
            with c2:
                if item.apply_url or item.source_url:
                    st.link_button("Apply", item.apply_url or item.source_url, use_container_width=True)
            with c3:
                if st.button("Details", key=f"sav_det_{item.id}", use_container_width=True):
                    st.session_state["selected_internship_id"] = item.id
                    on_navigate("Internship Details")
                    st.rerun()
            with c4:
                if st.button("Remove", key=f"sav_rm_{item.id}", use_container_width=True):
                    db.remove_saved_internship(profile.id, item.id)
                    st.rerun()
