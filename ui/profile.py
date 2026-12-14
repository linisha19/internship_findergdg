"""Page 2: Student Profile creation, editing, persistence, switching, and comparison."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

import streamlit as st

from config import SEARCH_MODES, SUPPORTED_DOMAINS
from core.profile_parser import compare_profiles, normalize_profile, validate_profile
from database.db import DatabaseManager
from database.models import StudentProfile
from ui.styles import render_hero
from utils.validators import clean_string_list


def render_profile_page(*, db: DatabaseManager, active_profile: Optional[StudentProfile]) -> Optional[StudentProfile]:
    render_hero("Student Profile", "Manage academic background, skills, projects, and discovery preferences.")

    if flash := st.session_state.pop("profile_flash_msg", None):
        st.success(flash)

    profiles = db.list_profiles()
    col_sel, col_new, col_del = st.columns([2.2, 1, 1])

    with col_sel:
        if profiles:
            labels = {p.id: f"{p.profile_name} ({p.degree or 'No degree'})" for p in profiles}
            current_id = active_profile.id if active_profile and active_profile.id in labels else profiles[0].id
            selected_id = st.selectbox(
                "Saved Profiles",
                options=list(labels.keys()),
                index=list(labels.keys()).index(current_id),
                format_func=lambda pid: labels[pid],
            )
            if active_profile is None or selected_id != active_profile.id:
                db.set_active_profile(selected_id)
                active_profile = db.get_profile(selected_id)
                st.session_state["active_profile_id"] = selected_id
                st.rerun()

    with col_new:
        st.markdown("<br>", unsafe_allow_html=True)
        if st.button("New Blank Profile", use_container_width=True):
            st.session_state["creating_new_profile"] = True
            st.rerun()

    with col_del:
        st.markdown("<br>", unsafe_allow_html=True)
        if active_profile and len(profiles) > 1:
            if st.button("Delete Active Profile", use_container_width=True):
                db.delete_profile(active_profile.id)
                st.session_state.pop("active_profile_id", None)
                st.success("Profile deleted.")
                st.rerun()

    is_new = st.session_state.get("creating_new_profile", False) or active_profile is None
    editing_target = None if is_new else active_profile

    if is_new and profiles:
        st.info("Creating a new profile. Fill in the required fields below and click Save Profile.")
        if st.button("Cancel New Profile"):
            st.session_state["creating_new_profile"] = False
            st.rerun()

    default_year = datetime.now().year + 1
    with st.form("student_profile_form", clear_on_submit=False):
        st.subheader("Required Academic & Career Information")
        r1c1, r1c2 = st.columns(2)
        with r1c1:
            profile_name = st.text_input(
                "Profile Name *",
                value=editing_target.profile_name if editing_target else "Primary Profile",
            )
            degree = st.text_input(
                "Degree / Course *",
                value=editing_target.degree if editing_target else "",
                placeholder="e.g., B.Tech Computer Science & Cybersecurity",
            )
            graduation_year = st.number_input(
                "Expected Graduation Year *",
                min_value=datetime.now().year - 6,
                max_value=datetime.now().year + 8,
                value=int(editing_target.graduation_year or default_year) if editing_target else default_year,
                step=1,
            )
        with r1c2:
            skills_raw = st.text_area(
                "Skills * (comma or newline separated)",
                value=", ".join(editing_target.skills) if editing_target else "",
                placeholder="Python, Linux, SQL, Docker, Machine Learning, Wireshark",
                height=105,
            )
            roles_raw = st.text_area(
                "Preferred Internship Roles * (comma or newline separated)",
                value=", ".join(editing_target.preferred_roles) if editing_target else "",
                placeholder="Cybersecurity Intern, AI Engineering Intern, Software Engineer Intern",
                height=85,
            )

        mode_keys = list(SEARCH_MODES.keys())
        current_mode = editing_target.search_mode if editing_target and editing_target.search_mode in mode_keys else "hybrid"
        search_mode = st.selectbox(
            "Default Search Mode *",
            options=mode_keys,
            index=mode_keys.index(current_mode),
            format_func=lambda k: SEARCH_MODES[k],
        )

        st.subheader("Optional Preferences & Background (Improves Ranking Without Excluding Matches)")
        o1, o2 = st.columns(2)
        with o1:
            full_name = st.text_input("Full Name", value=editing_target.full_name if editing_target else "")
            email = st.text_input("Email", value=editing_target.email if editing_target else "")
            preferred_domains = st.multiselect(
                "Preferred Domains",
                options=SUPPORTED_DOMAINS,
                default=[d for d in (editing_target.preferred_domains if editing_target else []) if d in SUPPORTED_DOMAINS],
            )
            locations_raw = st.text_input(
                "Preferred Locations (comma separated)",
                value=", ".join(editing_target.preferred_locations) if editing_target else "",
                placeholder="Bengaluru, Remote, United States",
            )
        with o2:
            work_modes = ["Any", "Remote", "Hybrid", "Onsite"]
            cur_wm = editing_target.work_mode if editing_target and editing_target.work_mode in work_modes else "Any"
            work_mode = st.selectbox("Work Mode Preference", options=work_modes, index=work_modes.index(cur_wm))
            companies_raw = st.text_input(
                "Preferred / Target Companies or Career URLs",
                value=", ".join(editing_target.preferred_companies) if editing_target else "",
                placeholder="Cloudflare, Anthropic, https://careers.google.com",
            )
            min_duration = st.number_input(
                "Minimum Duration (months, 0 = no preference)",
                min_value=0,
                max_value=24,
                value=int(editing_target.min_duration_months or 0) if editing_target else 0,
                step=1,
            )
            min_stipend = st.number_input(
                "Minimum Monthly Stipend (0 = no preference)",
                min_value=0.0,
                value=float(editing_target.min_stipend or 0.0) if editing_target else 0.0,
                step=500.0,
            )

        projects_raw = st.text_area(
            "Academic / Personal Projects (one per line)",
            value="\n".join(editing_target.academic_projects) if editing_target else "",
            placeholder="Built an OSINT threat intelligence collector in Python with FastAPI and SQLite",
            height=80,
        )
        certs_raw = st.text_input(
            "Certifications (comma separated)",
            value=", ".join(editing_target.certifications) if editing_target else "",
            placeholder="CompTIA Security+, AWS Cloud Practitioner",
        )
        additional_exp = st.text_area(
            "Additional Experience",
            value=editing_target.additional_experience if editing_target else "",
            height=75,
        )

        col_save, col_reset = st.columns([2, 1])
        with col_save:
            submitted = st.form_submit_button("Save Student Profile", type="primary", use_container_width=True)
        with col_reset:
            reset_clicked = st.form_submit_button("Reset Optional Fields", use_container_width=True)

        if reset_clicked and editing_target:
            cleared = normalize_profile(
                {
                    "id": editing_target.id,
                    "profile_name": editing_target.profile_name,
                    "degree": editing_target.degree,
                    "graduation_year": editing_target.graduation_year,
                    "skills": editing_target.skills,
                    "preferred_roles": editing_target.preferred_roles,
                    "search_mode": editing_target.search_mode,
                    "is_active": True,
                },
                existing_id=editing_target.id,
            )
            saved = db.save_profile(cleared)
            st.success("Optional fields reset while keeping core profile intact.")
            return saved

        if submitted:
            candidate = normalize_profile(
                {
                    "profile_name": profile_name,
                    "full_name": full_name,
                    "email": email,
                    "degree": degree,
                    "graduation_year": graduation_year,
                    "skills": clean_string_list(skills_raw),
                    "preferred_roles": clean_string_list(roles_raw),
                    "preferred_domains": preferred_domains,
                    "preferred_locations": clean_string_list(locations_raw),
                    "work_mode": work_mode,
                    "preferred_companies": clean_string_list(companies_raw),
                    "search_mode": search_mode,
                    "min_duration_months": min_duration if min_duration > 0 else None,
                    "min_stipend": min_stipend if min_stipend > 0 else None,
                    "additional_experience": additional_exp,
                    "academic_projects": [x.strip() for x in projects_raw.splitlines() if x.strip()],
                    "certifications": clean_string_list(certs_raw),
                    "is_active": True,
                },
                existing_id="" if is_new else (editing_target.id if editing_target else ""),
            )
            ok, errors = validate_profile(candidate)
            if not ok:
                for err in errors:
                    st.error(err)
            else:
                saved = db.save_profile(candidate)
                st.session_state["active_profile_id"] = saved.id
                st.session_state["creating_new_profile"] = False
                st.session_state["profile_flash_msg"] = f"Saved profile '{saved.profile_name}'."
                st.rerun()

    # Profile comparison tool
    if len(profiles) >= 2:
        with st.expander("Compare Two Saved Profiles"):
            c1, c2 = st.columns(2)
            p_map = {p.id: p for p in profiles}
            with c1:
                id_a = st.selectbox("Profile A", list(p_map.keys()), format_func=lambda x: p_map[x].profile_name, key="cmp_a")
            with c2:
                id_b = st.selectbox(
                    "Profile B",
                    list(p_map.keys()),
                    index=min(1, len(profiles) - 1),
                    format_func=lambda x: p_map[x].profile_name,
                    key="cmp_b",
                )
            diff = compare_profiles(p_map[id_a], p_map[id_b])
            d1, d2, d3 = st.columns(3)
            with d1:
                st.write("**Shared Skills**")
                st.write(", ".join(diff["shared_skills"]) or "None")
            with d2:
                st.write(f"**Unique to {diff['profile_a']}**")
                st.write(", ".join(diff["unique_to_a"]) or "None")
            with d3:
                st.write(f"**Unique to {diff['profile_b']}**")
                st.write(", ".join(diff["unique_to_b"]) or "None")

    return active_profile
