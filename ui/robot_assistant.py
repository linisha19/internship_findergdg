"""Interactive AI Robot assistant guiding conversational profile intake, review, and TinyFish discovery."""

from __future__ import annotations

import html
import re
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional

import streamlit as st

from config import SEARCH_MODES, SUPPORTED_DOMAINS, get_config
from core.discovery_engine import DiscoveryEngine, DiscoveryProgressEvent, PIPELINE_STAGES
from core.gap_analysis import analyze_overall_skill_gaps, compute_gap_fingerprint
from core.learning_roadmap import LearningRoadmapGenerator
from core.llm_client import LLMClient
from core.profile_parser import normalize_profile, validate_profile
from core.resume_analyser import ResumeAnalyser
from core.resume_parser import extract_text_from_bytes
from core.skill_extractor import deduplicate_skills
from core.tinyfish_client import TinyFishClient
from database.db import DatabaseManager
from database.models import ResumeAnalysisResult, StudentProfile
from ui.icons import get_robot_svg
from utils.validators import clean_string_list

ASSETS_ROBOT_LAPTOP_PATH = Path(__file__).resolve().parent.parent / "assets" / "robot_laptop.png"

COMMON_DEGREES = [
    "B.Tech Computer Science",
    "B.E. Software Engineering",
    "B.Sc Computer Science",
    "B.Tech Cybersecurity",
    "B.Tech Artificial Intelligence & Data Science",
    "M.Tech Computer Science",
    "M.Sc Data Science",
    "MCA",
    "Other",
]

COMMON_PROGRAMMING_LANGUAGES = [
    "Python",
    "JavaScript",
    "TypeScript",
    "Java",
    "C++",
    "C",
    "Go",
    "Rust",
    "SQL",
    "Bash",
]

COMMON_TOOLS = [
    "Git",
    "Docker",
    "Kubernetes",
    "Linux",
    "AWS",
    "FastAPI",
    "React",
    "PyTorch",
    "TensorFlow",
    "Scikit-learn",
    "Pandas",
    "Wireshark",
    "SIEM",
    "Terraform",
]

COMMON_TECHNICAL_SKILLS = [
    "Machine Learning",
    "Deep Learning",
    "Data Analysis",
    "Backend Development",
    "Full-Stack Development",
    "Cloud Architecture",
    "Cybersecurity",
    "Network Security",
    "OSINT",
    "NLP",
    "Computer Vision",
    "REST APIs",
    "Unit Testing",
    "CI/CD",
]

COMMON_ROLES = [
    "Software Engineering Intern",
    "AI Engineering Intern",
    "Machine Learning Intern",
    "Data Science Intern",
    "Cybersecurity Intern",
    "Cloud / DevOps Intern",
    "Web Development Intern",
    "Research Intern",
    "Product Management Intern",
]

ROBOT_QUESTIONS = [
    {"id": "welcome", "title": "Profile Identification & Student Name"},
    {"id": "degree", "title": "Academic Qualification & Institution"},
    {"id": "academic_status", "title": "Academic Status & Graduation Year"},
    {"id": "skills", "title": "Technical Skills, Languages, Tools & Resume"},
    {"id": "domains", "title": "Academic Interests & Preferred Domains"},
    {"id": "roles", "title": "Preferred Internship Roles"},
    {"id": "companies", "title": "Target Companies & Discovery Mode"},
    {"id": "locations", "title": "Preferred Locations & Work Mode"},
    {"id": "preferences", "title": "Duration, Stipend & Additional Requirements"},
    {"id": "review", "title": "Review & Confirm Information"},
]

_ROBOT_WIDGET_KEYS = [
    "rb_prof_name",
    "rb_full_name",
    "rb_email",
    "rb_deg_sel",
    "rb_deg_custom",
    "rb_uni",
    "rb_acad_status",
    "rb_grad_year",
    "rb_skills_multi",
    "rb_prog_langs",
    "rb_tools",
    "rb_skills_extra",
    "rb_doms",
    "rb_acad_interests",
    "rb_roles_multi",
    "rb_roles_extra",
    "rb_mode",
    "rb_companies",
    "rb_locs",
    "rb_wm",
    "rb_min_dur",
    "rb_min_stipend",
    "rb_add_reqs",
]


def _clear_robot_widget_keys() -> None:
    """Reset cached Streamlit widget keys so updated profile answers render accurately."""
    for key in _ROBOT_WIDGET_KEYS:
        st.session_state.pop(key, None)


def _extract_structured_notes(additional_experience: str) -> Dict[str, str]:
    """Parse structured robot metadata lines out of StudentProfile.additional_experience."""
    parsed = {
        "academic_status": "Undergraduate Student",
        "university": "",
        "academic_interests": "",
        "additional_requirements": "",
    }
    if not additional_experience:
        return parsed

    remaining: List[str] = []
    for part in [p.strip() for p in re.split(r"\s*\|\s*", additional_experience) if p.strip()]:
        if part.startswith("Academic Status:"):
            parsed["academic_status"] = part.split(":", 1)[1].strip() or "Undergraduate Student"
        elif part.startswith("Institution:"):
            parsed["university"] = part.split(":", 1)[1].strip()
        elif part.startswith("Academic Interests:"):
            parsed["academic_interests"] = part.split(":", 1)[1].strip()
        elif part.startswith("Additional Requirements:"):
            parsed["additional_requirements"] = part.split(":", 1)[1].strip()
        else:
            remaining.append(part)
    if remaining and not parsed["additional_requirements"]:
        parsed["additional_requirements"] = " | ".join(remaining)
    return parsed


def _build_answers_from_profile(profile: Optional[StudentProfile]) -> Dict:
    default_year = datetime.now().year + 1
    if not profile:
        return {
            "profile_name": "Primary Profile",
            "full_name": "",
            "email": "",
            "degree": "",
            "university": "",
            "academic_status": "Undergraduate Student",
            "graduation_year": default_year,
            "technical_skills": [],
            "programming_languages": [],
            "tools_technologies": [],
            "skills": [],
            "academic_interests": "",
            "preferred_domains": [],
            "preferred_roles": [],
            "search_mode": "hybrid",
            "preferred_companies": [],
            "preferred_locations": [],
            "work_mode": "Any",
            "min_duration_months": 0,
            "min_stipend": 0.0,
            "additional_requirements": "",
        }

    notes = _extract_structured_notes(profile.additional_experience)
    langs_set = {x.lower() for x in COMMON_PROGRAMMING_LANGUAGES}
    tools_set = {x.lower() for x in COMMON_TOOLS}
    prog_langs = [s for s in profile.skills if s.lower() in langs_set]
    tools_tech = [s for s in profile.skills if s.lower() in tools_set]
    tech_skills = [s for s in profile.skills if s.lower() not in langs_set and s.lower() not in tools_set]

    return {
        "profile_name": profile.profile_name,
        "full_name": profile.full_name,
        "email": profile.email,
        "degree": profile.degree,
        "university": notes["university"],
        "academic_status": notes["academic_status"],
        "graduation_year": int(profile.graduation_year or default_year),
        "technical_skills": tech_skills,
        "programming_languages": prog_langs,
        "tools_technologies": tools_tech,
        "skills": list(profile.skills),
        "academic_interests": notes["academic_interests"],
        "preferred_domains": list(profile.preferred_domains),
        "preferred_roles": list(profile.preferred_roles),
        "search_mode": profile.search_mode,
        "preferred_companies": list(profile.preferred_companies),
        "preferred_locations": list(profile.preferred_locations),
        "work_mode": profile.work_mode,
        "min_duration_months": int(profile.min_duration_months or 0),
        "min_stipend": float(profile.min_stipend or 0.0),
        "additional_requirements": notes["additional_requirements"],
    }


def _init_robot_state(active_profile: Optional[StudentProfile]) -> None:
    if "robot_answers" not in st.session_state:
        st.session_state["robot_answers"] = _build_answers_from_profile(active_profile)
    if "robot_step" not in st.session_state:
        if active_profile and active_profile.skills and active_profile.preferred_roles and active_profile.degree:
            st.session_state["robot_step"] = len(ROBOT_QUESTIONS) - 1
            st.session_state["robot_state"] = "idle"
        else:
            st.session_state["robot_step"] = 0
            st.session_state["robot_state"] = "speaking"
    if "robot_state" not in st.session_state:
        st.session_state["robot_state"] = "speaking"
    if "robot_last_message" not in st.session_state:
        if active_profile and active_profile.skills:
            st.session_state["robot_last_message"] = (
                f"Welcome back. I loaded your saved profile '{active_profile.profile_name}'. "
                "Review your details below to launch live TinyFish discovery, edit any answer, "
                "or open the laptop on the right to view existing results."
            )
        else:
            st.session_state["robot_last_message"] = (
                "Hello. I am your AI Internship Discovery Assistant. I will guide you through one focused question "
                "at a time about your academic background, skills, and career goals, then launch live TinyFish research "
                "and populate all modules inside the laptop workstation."
            )


def _sync_answers_from_profile(profile: StudentProfile) -> None:
    st.session_state["robot_answers"] = _build_answers_from_profile(profile)
    _clear_robot_widget_keys()


def _combine_skills_from_answers(answers: Dict) -> List[str]:
    return deduplicate_skills(
        [
            *(answers.get("technical_skills") or []),
            *(answers.get("programming_languages") or []),
            *(answers.get("tools_technologies") or []),
            *(answers.get("skills") or []),
        ]
    )


def _run_tinyfish_pipeline_from_robot(
    *,
    db: DatabaseManager,
    profile: StudentProfile,
    resume_analysis: Optional[ResumeAnalysisResult],
    status_placeholder,
    progress_placeholder,
) -> None:
    cfg = get_config()
    if st.session_state.get("search_in_progress", False):
        return

    if not cfg.has_tinyfish_key:
        st.session_state["robot_state"] = "idle"
        st.session_state["robot_last_error"] = (
            "TINYFISH_API_KEY is missing. Your profile was saved to SQLite, but live discovery requires "
            "TINYFISH_API_KEY in .env or Streamlit Secrets."
        )
        st.session_state["robot_last_message"] = (
            "Your profile has been saved to SQLite, but TINYFISH_API_KEY is not configured. "
            "Open Settings & API Status inside the laptop to verify your configuration."
        )
        return

    st.session_state["search_in_progress"] = True
    st.session_state["robot_state"] = "processing"
    st.session_state["robot_last_error"] = ""
    st.session_state["live_monitor_logs"] = []

    try:
        def _on_progress(ev: DiscoveryProgressEvent) -> None:
            pct = int(((ev.stage_index + 1) / len(PIPELINE_STAGES)) * 100)
            progress_placeholder.progress(
                min(100, pct),
                text=f"Stage {ev.stage_index + 1}/{len(PIPELINE_STAGES)}: {ev.stage_name}",
            )
            st.session_state["live_monitor_logs"].append(f"[{ev.stage_name}] {ev.detail}")
            st.session_state["live_monitor_stats"] = {
                "stage_index": ev.stage_index,
                "stage_name": ev.stage_name,
                "tasks_submitted": ev.tasks_submitted,
                "tasks_succeeded": ev.tasks_succeeded,
                "tasks_failed": ev.tasks_failed,
                "opportunities_discovered": ev.opportunities_discovered,
                "elapsed_seconds": ev.elapsed_seconds,
                "errors": [],
            }
            status_placeholder.info(
                f"{ev.stage_name}: {ev.detail} | "
                f"Submitted: {ev.tasks_submitted} | Completed: {ev.tasks_succeeded} | Failed: {ev.tasks_failed} | "
                f"Found: {ev.opportunities_discovered} | Elapsed: {ev.elapsed_seconds}s"
            )

        tf_client = TinyFishClient(config=cfg, db=db)
        llm_client = LLMClient(config=cfg, db=db)
        weights = st.session_state.get("scoring_weights")
        engine = DiscoveryEngine(
            tinyfish_client=tf_client,
            llm_client=llm_client,
            db=db,
            config=cfg,
            scoring_weights=weights,
        )

        run_res = engine.run_discovery(
            profile,
            search_mode=profile.search_mode,
            target_companies=profile.preferred_companies,
            resume_analysis=resume_analysis,
            max_queries=3,
            max_agent_visits=2,
            verify_top_n=2,
            on_progress=_on_progress,
        )
        st.session_state["last_discovery_run"] = run_res
        st.session_state["live_monitor_stats"] = {
            "stage_index": len(PIPELINE_STAGES) - 1,
            "stage_name": PIPELINE_STAGES[-1],
            "tasks_submitted": run_res.tasks_submitted,
            "tasks_succeeded": run_res.tasks_succeeded,
            "tasks_failed": run_res.tasks_failed,
            "opportunities_discovered": len(run_res.listings),
            "elapsed_seconds": run_res.duration_seconds,
            "errors": list(run_res.errors),
        }

        if run_res.listings:
            fp = compute_gap_fingerprint(profile, run_res.listings[:15], resume_analysis)
            gap_report = analyze_overall_skill_gaps(profile, run_res.listings, resume_analysis, top_n=15)
            db.save_gap_analysis(profile.id, fp, gap_report)
            roadmap = LearningRoadmapGenerator(llm_client=llm_client).generate(profile=profile, gap_report=gap_report)
            db.save_learning_roadmap(profile.id, fp, roadmap)

            st.session_state["robot_state"] = "completed"
            st.session_state["robot_last_error"] = ""
            st.session_state["robot_last_message"] = (
                f"Processing complete. TinyFish discovered and evaluated {len(run_res.listings)} internship opportunity(ies) "
                f"in {run_res.duration_seconds:.1f}s ({run_res.tasks_succeeded}/{run_res.tasks_submitted} tasks succeeded). "
                "Open the laptop workstation to inspect ranked matches, skill gaps, and your roadmap."
            )
        else:
            st.session_state["robot_state"] = "idle"
            err_note = run_res.errors[0] if run_res.errors else "No matching open postings were returned."
            st.session_state["robot_last_error"] = (
                f"TinyFish completed {run_res.tasks_succeeded}/{run_res.tasks_submitted} tasks "
                f"({run_res.tasks_failed} failed) with 0 matching listings. Detail: {err_note}"
            )
            st.session_state["robot_last_message"] = (
                "TinyFish finished scanning, but no live postings matched cleanly. "
                "You can retry, broaden your roles/companies, or inspect Live Search Monitor inside the laptop."
            )
    except Exception as exc:
        st.session_state["robot_state"] = "idle"
        st.session_state["robot_last_error"] = f"TinyFish pipeline failed unexpectedly: {exc}"
        st.session_state["robot_last_message"] = (
            "An error occurred while running TinyFish discovery. Review the error below to retry or adjust requirements."
        )
    finally:
        st.session_state["search_in_progress"] = False


def render_robot_assistant(
    *,
    db: DatabaseManager,
    active_profile: Optional[StudentProfile],
    resume_analysis: Optional[ResumeAnalysisResult],
    on_open_laptop: Callable[[Optional[str]], None],
) -> Optional[StudentProfile]:
    """Render the interactive conversational AI Robot panel."""
    _init_robot_state(active_profile)

    answers: Dict = st.session_state["robot_answers"]
    step_idx: int = int(st.session_state["robot_step"])
    step_idx = max(0, min(len(ROBOT_QUESTIONS) - 1, step_idx))
    st.session_state["robot_step"] = step_idx
    robot_state: str = st.session_state["robot_state"]
    total_steps = len(ROBOT_QUESTIONS)
    pct = int(((step_idx + 1) / total_steps) * 100)
    current_q = ROBOT_QUESTIONS[step_idx]

    st.markdown('<div class="tf-robot-panel">', unsafe_allow_html=True)

    # Display supplied 3D robot & laptop workstation image when present and readable
    if ASSETS_ROBOT_LAPTOP_PATH.exists():
        try:
            st.image(str(ASSETS_ROBOT_LAPTOP_PATH), use_container_width=True)
        except Exception:
            pass

    # Interactive state-reactive robot header (single-line HTML avoids Markdown code-block escaping)
    svg_markup = get_robot_svg(robot_state)
    msg_html = html.escape(st.session_state["robot_last_message"])
    header_html = (
        f'<div class="tf-robot-state-{html.escape(robot_state)}">'
        f'<div class="tf-robot-stage">'
        f'<div class="tf-robot-svg-wrap">{svg_markup}</div>'
        f'<div>'
        f'<div style="font-size:0.78rem; text-transform:uppercase; letter-spacing:0.05em; color:#0891b2; font-weight:700;">'
        f'AI Assistant | Step {step_idx + 1} of {total_steps}: {html.escape(current_q["title"])}'
        f'</div>'
        f'<div style="font-size:1.15rem; font-weight:700; color:#0f2942; margin:0.2rem 0 0.35rem 0;">'
        f'Internship Intelligence Assistant'
        f'</div>'
        f'<div style="font-size:0.88rem; color:#334155;">{msg_html}</div>'
        f'</div>'
        f'</div>'
        f'<div class="tf-progress-track" aria-label="Questionnaire progress: {pct}%">'
        f'<div class="tf-progress-fill" style="width:{pct}%;"></div>'
        f'</div>'
        f'</div>'
    )
    st.markdown(header_html, unsafe_allow_html=True)

    # Quick profile reuse / restart bar
    top_l, top_r = st.columns([1.4, 1])
    with top_l:
        if active_profile and step_idx < total_steps - 1:
            if st.button("Load Saved Profile & Jump to Review", key="rb_load_saved", use_container_width=True):
                _sync_answers_from_profile(active_profile)
                st.session_state["robot_step"] = total_steps - 1
                st.session_state["robot_state"] = "feedback"
                st.session_state["robot_last_error"] = ""
                st.session_state["robot_last_message"] = (
                    f"Loaded '{active_profile.profile_name}'. Review your answers and run live discovery when ready."
                )
                st.rerun()
    with top_r:
        if st.button("Restart Guided Questions", key="rb_restart", use_container_width=True):
            _clear_robot_widget_keys()
            st.session_state["robot_step"] = 0
            st.session_state["robot_state"] = "speaking"
            st.session_state["robot_last_error"] = ""
            st.session_state["robot_last_message"] = "Restarting guided setup. Let us confirm your profile details one question at a time."
            st.rerun()

    # Step-by-step conversational question flow
    if current_q["id"] == "welcome":
        st.markdown(
            '<div class="tf-robot-bubble"><strong>Question 1:</strong> How should we identify your profile, and what is your name?</div>',
            unsafe_allow_html=True,
        )
        st.caption("A profile label helps you save and switch between multiple search configurations.")
        p_name = st.text_input("Profile Label *", value=answers.get("profile_name", "Primary Profile"), key="rb_prof_name")
        c1, c2 = st.columns(2)
        with c1:
            f_name = st.text_input("Student Full Name (optional)", value=answers.get("full_name", ""), key="rb_full_name")
        with c2:
            email_val = st.text_input("Email Address (optional, for report delivery)", value=answers.get("email", ""), key="rb_email")

        _, c_next = st.columns(2)
        with c_next:
            if st.button("Continue", type="primary", key="rb_next_0", use_container_width=True):
                if not p_name.strip():
                    st.error("Please provide a profile label.")
                else:
                    answers["profile_name"] = p_name.strip()
                    answers["full_name"] = f_name.strip()
                    answers["email"] = email_val.strip()
                    st.session_state["robot_step"] = 1
                    st.session_state["robot_state"] = "speaking"
                    st.session_state["robot_last_message"] = "Recorded. Next, tell me your academic qualification and institution."
                    st.rerun()

    elif current_q["id"] == "degree":
        st.markdown(
            '<div class="tf-robot-bubble"><strong>Question 2:</strong> What is your academic qualification, and which university or institution do you attend?</div>',
            unsafe_allow_html=True,
        )
        st.caption("Companies check your degree track to verify educational eligibility.")
        existing_deg = answers.get("degree", "")
        preset_idx = COMMON_DEGREES.index(existing_deg) if existing_deg in COMMON_DEGREES else (len(COMMON_DEGREES) - 1 if existing_deg else 0)
        selected_deg = st.selectbox("Select Degree / Course *", options=COMMON_DEGREES, index=preset_idx, key="rb_deg_sel")
        custom_deg = ""
        if selected_deg == "Other":
            custom_deg = st.text_input(
                "Specify Degree / Course *",
                value=existing_deg if existing_deg not in COMMON_DEGREES else "",
                key="rb_deg_custom",
            )
        uni = st.text_input("University or Institution (optional)", value=answers.get("university", ""), key="rb_uni")

        c_prev, c_next = st.columns(2)
        with c_prev:
            if st.button("Previous", key="rb_back_1", use_container_width=True):
                answers["degree"] = custom_deg.strip() if selected_deg == "Other" else selected_deg
                answers["university"] = uni.strip()
                st.session_state["robot_step"] = 0
                st.session_state["robot_state"] = "speaking"
                st.rerun()
        with c_next:
            if st.button("Continue", type="primary", key="rb_next_1", use_container_width=True):
                final_deg = custom_deg.strip() if selected_deg == "Other" else selected_deg
                if not final_deg:
                    st.error("Please enter your degree or course.")
                else:
                    answers["degree"] = final_deg
                    answers["university"] = uni.strip()
                    st.session_state["robot_step"] = 2
                    st.session_state["robot_state"] = "speaking"
                    st.session_state["robot_last_message"] = "Got it. Now confirm your current academic status and expected graduation year."
                    st.rerun()

    elif current_q["id"] == "academic_status":
        st.markdown(
            '<div class="tf-robot-bubble"><strong>Question 3:</strong> What is your current academic status and expected graduation year?</div>',
            unsafe_allow_html=True,
        )
        st.caption("Many internships require a specific graduation cohort (for example, Class of 2027 or 2028).")
        statuses = [
            "Undergraduate Student",
            "Postgraduate / Masters Student",
            "Doctoral / PhD Candidate",
            "Final-Year Student",
            "Recent Graduate",
        ]
        cur_status = answers.get("academic_status", statuses[0])
        acad_status = st.selectbox(
            "Current Academic Status *",
            options=statuses,
            index=statuses.index(cur_status) if cur_status in statuses else 0,
            key="rb_acad_status",
        )
        grad_year = st.number_input(
            "Expected Graduation Year *",
            min_value=datetime.now().year - 4,
            max_value=datetime.now().year + 8,
            value=int(answers.get("graduation_year") or (datetime.now().year + 1)),
            step=1,
            key="rb_grad_year",
        )

        c_prev, c_next = st.columns(2)
        with c_prev:
            if st.button("Previous", key="rb_back_2", use_container_width=True):
                answers["academic_status"] = acad_status
                answers["graduation_year"] = int(grad_year)
                st.session_state["robot_step"] = 1
                st.session_state["robot_state"] = "speaking"
                st.rerun()
        with c_next:
            if st.button("Continue", type="primary", key="rb_next_2", use_container_width=True):
                answers["academic_status"] = acad_status
                answers["graduation_year"] = int(grad_year)
                st.session_state["robot_step"] = 3
                st.session_state["robot_state"] = "speaking"
                st.session_state["robot_last_message"] = "Saved. Next, list your technical skills, programming languages, and tools, or upload a resume."
                st.rerun()

    elif current_q["id"] == "skills":
        st.markdown(
            '<div class="tf-robot-bubble"><strong>Question 4:</strong> Which technical skills, programming languages, and tools do you use?</div>',
            unsafe_allow_html=True,
        )
        st.caption("You can also upload your resume (PDF, DOCX, TXT) to automatically extract skills and proof.")
        cur_skills = _combine_skills_from_answers(answers)
        pre_tech = [s for s in (answers.get("technical_skills") or cur_skills) if s in COMMON_TECHNICAL_SKILLS]
        pre_langs = [s for s in (answers.get("programming_languages") or cur_skills) if s in COMMON_PROGRAMMING_LANGUAGES]
        pre_tools = [s for s in (answers.get("tools_technologies") or cur_skills) if s in COMMON_TOOLS]
        known_set = set(COMMON_TECHNICAL_SKILLS + COMMON_PROGRAMMING_LANGUAGES + COMMON_TOOLS)
        extra_existing = [s for s in cur_skills if s not in known_set]

        picked_tech = st.multiselect("Technical Skills", options=COMMON_TECHNICAL_SKILLS, default=pre_tech, key="rb_skills_multi")
        c_l, c_t = st.columns(2)
        with c_l:
            picked_langs = st.multiselect("Programming Languages", options=COMMON_PROGRAMMING_LANGUAGES, default=pre_langs, key="rb_prog_langs")
        with c_t:
            picked_tools = st.multiselect("Tools & Technologies", options=COMMON_TOOLS, default=pre_tools, key="rb_tools")

        extra_skills_raw = st.text_input(
            "Additional Skills, Languages, or Tools (comma separated)",
            value=", ".join(extra_existing),
            placeholder="e.g. Go, Burp Suite, GraphQL, Airflow",
            key="rb_skills_extra",
        )

        with st.expander("Optional: Upload Resume (PDF, DOCX, TXT) to Auto-Extract Skills"):
            up_file = st.file_uploader("Upload Resume", type=["pdf", "docx", "txt"], key="rb_resume_up")
            if up_file is not None and st.button("Extract Skills from Resume", key="rb_parse_resume_btn"):
                try:
                    cfg = get_config()
                    doc = extract_text_from_bytes(up_file.name, up_file.getvalue(), max_bytes=cfg.max_resume_bytes)
                    prof_id = active_profile.id if active_profile else "temp_prof"
                    analyser = ResumeAnalyser(llm_client=LLMClient(config=cfg, db=db))
                    res_analysis = analyser.analyse(profile_id=prof_id, doc=doc)
                    st.session_state["pending_robot_resume"] = res_analysis
                    merged = deduplicate_skills(
                        [
                            *picked_tech,
                            *picked_langs,
                            *picked_tools,
                            *clean_string_list(extra_skills_raw),
                            *res_analysis.technical_skills,
                            *res_analysis.programming_languages,
                            *res_analysis.frameworks,
                            *res_analysis.tools,
                        ]
                    )
                    answers["technical_skills"] = [s for s in merged if s in COMMON_TECHNICAL_SKILLS]
                    answers["programming_languages"] = [s for s in merged if s in COMMON_PROGRAMMING_LANGUAGES]
                    answers["tools_technologies"] = [s for s in merged if s in COMMON_TOOLS]
                    answers["skills"] = merged
                    if res_analysis.graduation_year:
                        answers["graduation_year"] = res_analysis.graduation_year
                    _clear_robot_widget_keys()
                    st.session_state["robot_state"] = "feedback"
                    st.session_state["robot_last_message"] = (
                        f"Extracted {len(res_analysis.technical_skills)} skills from '{up_file.name}'. "
                        "Verify your combined skills below and click Continue."
                    )
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))

        c_prev, c_next = st.columns(2)
        with c_prev:
            if st.button("Previous", key="rb_back_3", use_container_width=True):
                answers["technical_skills"] = list(picked_tech)
                answers["programming_languages"] = list(picked_langs)
                answers["tools_technologies"] = list(picked_tools)
                answers["skills"] = deduplicate_skills([*picked_tech, *picked_langs, *picked_tools, *clean_string_list(extra_skills_raw)])
                st.session_state["robot_step"] = 2
                st.session_state["robot_state"] = "speaking"
                st.rerun()
        with c_next:
            if st.button("Continue", type="primary", key="rb_next_3", use_container_width=True):
                combined_skills = deduplicate_skills([*picked_tech, *picked_langs, *picked_tools, *clean_string_list(extra_skills_raw)])
                if not combined_skills:
                    st.error("Please select or enter at least one technical skill, language, or tool.")
                else:
                    answers["technical_skills"] = list(picked_tech)
                    answers["programming_languages"] = list(picked_langs)
                    answers["tools_technologies"] = list(picked_tools)
                    answers["skills"] = combined_skills
                    st.session_state["robot_step"] = 4
                    st.session_state["robot_state"] = "speaking"
                    st.session_state["robot_last_message"] = "Skills updated. Which academic interests and preferred domains fit your goals?"
                    st.rerun()

    elif current_q["id"] == "domains":
        st.markdown(
            '<div class="tf-robot-bubble"><strong>Question 5:</strong> What are your academic interests and preferred industry domains?</div>',
            unsafe_allow_html=True,
        )
        cur_doms = [d for d in answers.get("preferred_domains", []) if d in SUPPORTED_DOMAINS]
        sel_doms = st.multiselect("Preferred Domains", options=SUPPORTED_DOMAINS, default=cur_doms, key="rb_doms")
        acad_interests = st.text_input(
            "Academic / Research Interests (optional)",
            value=answers.get("academic_interests", ""),
            placeholder="e.g. Threat intelligence, Distributed systems, Applied NLP",
            key="rb_acad_interests",
        )

        c_prev, c_next = st.columns(2)
        with c_prev:
            if st.button("Previous", key="rb_back_4", use_container_width=True):
                answers["preferred_domains"] = sel_doms
                answers["academic_interests"] = acad_interests.strip()
                st.session_state["robot_step"] = 3
                st.session_state["robot_state"] = "speaking"
                st.rerun()
        with c_next:
            if st.button("Continue", type="primary", key="rb_next_4", use_container_width=True):
                answers["preferred_domains"] = sel_doms
                answers["academic_interests"] = acad_interests.strip()
                st.session_state["robot_step"] = 5
                st.session_state["robot_state"] = "speaking"
                st.session_state["robot_last_message"] = "Noted. Next, select the specific internship role titles you are targeting."
                st.rerun()

    elif current_q["id"] == "roles":
        st.markdown(
            '<div class="tf-robot-bubble"><strong>Question 6:</strong> Which internship roles would you like to apply for?</div>',
            unsafe_allow_html=True,
        )
        cur_roles = answers.get("preferred_roles", [])
        pre_roles = [r for r in cur_roles if r in COMMON_ROLES]
        extra_roles = [r for r in cur_roles if r not in COMMON_ROLES]

        sel_roles = st.multiselect("Preferred Internship Roles *", options=COMMON_ROLES, default=pre_roles, key="rb_roles_multi")
        extra_roles_raw = st.text_input(
            "Additional Role Titles (comma separated)",
            value=", ".join(extra_roles),
            placeholder="e.g. Threat Intelligence Intern, Backend Intern",
            key="rb_roles_extra",
        )

        c_prev, c_next = st.columns(2)
        with c_prev:
            if st.button("Previous", key="rb_back_5", use_container_width=True):
                answers["preferred_roles"] = clean_string_list([*sel_roles, *clean_string_list(extra_roles_raw)])
                st.session_state["robot_step"] = 4
                st.session_state["robot_state"] = "speaking"
                st.rerun()
        with c_next:
            if st.button("Continue", type="primary", key="rb_next_5", use_container_width=True):
                final_roles = clean_string_list([*sel_roles, *clean_string_list(extra_roles_raw)])
                if not final_roles:
                    st.error("Please select or enter at least one preferred internship role.")
                else:
                    answers["preferred_roles"] = final_roles
                    st.session_state["robot_step"] = 6
                    st.session_state["robot_state"] = "speaking"
                    st.session_state["robot_last_message"] = "Great. Choose how TinyFish should search and whether you have target companies."
                    st.rerun()

    elif current_q["id"] == "companies":
        st.markdown(
            '<div class="tf-robot-bubble"><strong>Question 7:</strong> Which discovery mode should TinyFish use, and do you have target companies?</div>',
            unsafe_allow_html=True,
        )
        mode_keys = list(SEARCH_MODES.keys())
        cur_mode = answers.get("search_mode", "hybrid")
        mode_choice = st.radio(
            "Discovery Mode",
            options=mode_keys,
            index=mode_keys.index(cur_mode) if cur_mode in mode_keys else 2,
            format_func=lambda k: SEARCH_MODES[k],
            horizontal=True,
            key="rb_mode",
        )
        companies_raw = st.text_input(
            "Preferred Companies or Career URLs (required for My Target Companies)",
            value=", ".join(answers.get("preferred_companies", [])),
            placeholder="e.g. Cloudflare, Stripe, https://boards.greenhouse.io/anthropic",
            key="rb_companies",
        )

        c_prev, c_next = st.columns(2)
        with c_prev:
            if st.button("Previous", key="rb_back_6", use_container_width=True):
                answers["search_mode"] = mode_choice
                answers["preferred_companies"] = clean_string_list(companies_raw)
                st.session_state["robot_step"] = 5
                st.session_state["robot_state"] = "speaking"
                st.rerun()
        with c_next:
            if st.button("Continue", type="primary", key="rb_next_6", use_container_width=True):
                comps = clean_string_list(companies_raw)
                if mode_choice == "target" and not comps:
                    st.error("My Target Companies mode requires at least one company name or career portal URL.")
                else:
                    answers["search_mode"] = mode_choice
                    answers["preferred_companies"] = comps
                    st.session_state["robot_step"] = 7
                    st.session_state["robot_state"] = "speaking"
                    st.session_state["robot_last_message"] = "Now specify your preferred locations and remote, hybrid, or onsite preference."
                    st.rerun()

    elif current_q["id"] == "locations":
        st.markdown(
            '<div class="tf-robot-bubble"><strong>Question 8:</strong> Where would you prefer to work, and what is your work-mode preference?</div>',
            unsafe_allow_html=True,
        )
        c1, c2 = st.columns(2)
        with c1:
            loc_raw = st.text_input(
                "Preferred Locations (comma separated, optional)",
                value=", ".join(answers.get("preferred_locations", [])),
                placeholder="e.g. Remote, Bengaluru, San Francisco",
                key="rb_locs",
            )
        with c2:
            wms = ["Any", "Remote", "Hybrid", "Onsite"]
            cur_wm = answers.get("work_mode", "Any")
            wm_choice = st.selectbox("Work Mode Preference", options=wms, index=wms.index(cur_wm) if cur_wm in wms else 0, key="rb_wm")

        c_prev, c_next = st.columns(2)
        with c_prev:
            if st.button("Previous", key="rb_back_7", use_container_width=True):
                answers["preferred_locations"] = clean_string_list(loc_raw)
                answers["work_mode"] = wm_choice
                st.session_state["robot_step"] = 6
                st.session_state["robot_state"] = "speaking"
                st.rerun()
        with c_next:
            if st.button("Continue", type="primary", key="rb_next_7", use_container_width=True):
                answers["preferred_locations"] = clean_string_list(loc_raw)
                answers["work_mode"] = wm_choice
                st.session_state["robot_step"] = 8
                st.session_state["robot_state"] = "speaking"
                st.session_state["robot_last_message"] = "Final step before review: set optional duration, stipend, and additional requirements."
                st.rerun()

    elif current_q["id"] == "preferences":
        st.markdown(
            '<div class="tf-robot-bubble"><strong>Question 9:</strong> Do you have preferred internship duration, stipend expectations, or additional requirements?</div>',
            unsafe_allow_html=True,
        )
        st.caption("These preferences guide ranking without hiding strong opportunities that omit stipend or duration.")
        c1, c2 = st.columns(2)
        with c1:
            min_dur = st.number_input(
                "Minimum Duration Preference (months, 0 = flexible)",
                min_value=0,
                max_value=24,
                value=int(answers.get("min_duration_months") or 0),
                step=1,
                key="rb_min_dur",
            )
        with c2:
            min_stipend = st.number_input(
                "Minimum Monthly Stipend Preference (0 = flexible)",
                min_value=0.0,
                value=float(answers.get("min_stipend") or 0.0),
                step=500.0,
                key="rb_min_stipend",
            )
        add_reqs = st.text_area(
            "Additional Requirements or Notes (optional)",
            value=answers.get("additional_requirements", ""),
            placeholder="e.g. Summer 2027 intake, visa sponsorship required, open-source security focus",
            height=70,
            key="rb_add_reqs",
        )

        c_prev, c_next = st.columns(2)
        with c_prev:
            if st.button("Previous", key="rb_back_8", use_container_width=True):
                answers["min_duration_months"] = int(min_dur)
                answers["min_stipend"] = float(min_stipend)
                answers["additional_requirements"] = add_reqs.strip()
                st.session_state["robot_step"] = 7
                st.session_state["robot_state"] = "speaking"
                st.rerun()
        with c_next:
            if st.button("Review Answers", type="primary", key="rb_next_8", use_container_width=True):
                answers["min_duration_months"] = int(min_dur)
                answers["min_stipend"] = float(min_stipend)
                answers["additional_requirements"] = add_reqs.strip()
                st.session_state["robot_step"] = 9
                st.session_state["robot_state"] = "feedback"
                st.session_state["robot_last_message"] = (
                    "All questionnaire steps are complete. Review your summary below, then save your profile "
                    "or confirm to start live TinyFish discovery."
                )
                st.rerun()

    elif current_q["id"] == "review":
        st.markdown(
            '<div class="tf-robot-bubble"><strong>Review & Confirm:</strong> Verify your collected requirements before saving or running paid TinyFish research.</div>',
            unsafe_allow_html=True,
        )
        if st.session_state.get("robot_last_error"):
            st.error(st.session_state["robot_last_error"])

        combined_skills = _combine_skills_from_answers(answers)
        r1, r2 = st.columns(2)
        with r1:
            st.write(f"**Profile Label:** {answers.get('profile_name', 'Primary Profile')}")
            if answers.get("full_name"):
                st.write(f"**Student Name:** {answers['full_name']}")
            if answers.get("email"):
                st.write(f"**Email:** {answers['email']}")
            st.write(f"**Qualification:** {answers.get('degree', 'Not stated')} ({answers.get('academic_status', '')})")
            if answers.get("university"):
                st.write(f"**Institution:** {answers['university']}")
            st.write(f"**Graduation Year:** {answers.get('graduation_year', 'Not stated')}")
            st.write(f"**Domains:** {', '.join(answers.get('preferred_domains', [])) or 'Any'}")
            if answers.get("academic_interests"):
                st.write(f"**Academic Interests:** {answers['academic_interests']}")
        with r2:
            st.write(f"**All Skills & Tools:** {', '.join(combined_skills) or 'None'}")
            st.write(f"**Target Roles:** {', '.join(answers.get('preferred_roles', [])) or 'None'}")
            st.write(f"**Discovery Mode:** {SEARCH_MODES.get(answers.get('search_mode', 'hybrid'), 'Hybrid')}")
            if answers.get("preferred_companies"):
                st.write(f"**Target Companies:** {', '.join(answers['preferred_companies'])}")
            st.write(
                f"**Location / Work Mode:** {', '.join(answers.get('preferred_locations', [])) or 'Any'} ({answers.get('work_mode', 'Any')})"
            )
            dur_disp = f"{answers['min_duration_months']} months+" if answers.get("min_duration_months") else "Flexible"
            stip_disp = f"{answers['min_stipend']:.0f}+" if answers.get("min_stipend") else "Flexible"
            st.write(f"**Duration / Stipend:** {dur_disp} | {stip_disp}")
            if answers.get("additional_requirements"):
                st.write(f"**Additional Requirements:** {answers['additional_requirements']}")

        b1, b2, b3 = st.columns([1, 1.4, 1.2])
        with b1:
            if st.button("Edit Answers", key="rb_back_9", use_container_width=True):
                st.session_state["robot_step"] = 0
                st.session_state["robot_state"] = "speaking"
                st.rerun()
        with b2:
            if st.session_state.get("search_in_progress"):
                st.session_state["search_in_progress"] = False
            run_btn = st.button(
                "Confirm and Start Live Discovery",
                type="primary",
                key="rb_confirm_run",
                use_container_width=True,
            )
        with b3:
            save_only_btn = st.button("Save Profile Only", key="rb_save_only", use_container_width=True)

        if run_btn or save_only_btn:
            extra_notes: List[str] = []
            if answers.get("academic_status"):
                extra_notes.append(f"Academic Status: {answers['academic_status']}")
            if answers.get("university"):
                extra_notes.append(f"Institution: {answers['university']}")
            if answers.get("academic_interests"):
                extra_notes.append(f"Academic Interests: {answers['academic_interests']}")
            if answers.get("additional_requirements"):
                extra_notes.append(f"Additional Requirements: {answers['additional_requirements']}")

            candidate_prof = normalize_profile(
                {
                    "profile_name": answers.get("profile_name", "Primary Profile"),
                    "full_name": answers.get("full_name", ""),
                    "email": answers.get("email") or (active_profile.email if active_profile else ""),
                    "degree": answers.get("degree", ""),
                    "graduation_year": answers.get("graduation_year"),
                    "skills": combined_skills,
                    "preferred_roles": answers.get("preferred_roles", []),
                    "preferred_domains": answers.get("preferred_domains", []),
                    "preferred_locations": answers.get("preferred_locations", []),
                    "work_mode": answers.get("work_mode", "Any"),
                    "preferred_companies": answers.get("preferred_companies", []),
                    "search_mode": answers.get("search_mode", "hybrid"),
                    "min_duration_months": answers.get("min_duration_months") or None,
                    "min_stipend": answers.get("min_stipend") or None,
                    "additional_experience": " | ".join(extra_notes),
                    "academic_projects": active_profile.academic_projects if active_profile else [],
                    "certifications": active_profile.certifications if active_profile else [],
                    "is_active": True,
                },
                existing_id=active_profile.id if active_profile else "",
            )
            ok, errors = validate_profile(candidate_prof)
            if not ok:
                for err in errors:
                    st.error(err)
            else:
                saved = db.save_profile(candidate_prof)
                st.session_state["active_profile_id"] = saved.id
                active_profile = saved

                pending_res: Optional[ResumeAnalysisResult] = st.session_state.pop("pending_robot_resume", None)
                if pending_res is not None:
                    pending_res.profile_id = saved.id
                    pending_res.confirmed_by_user = True
                    db.save_resume_analysis(pending_res)
                    resume_analysis = pending_res

                if save_only_btn:
                    st.session_state["robot_state"] = "completed"
                    st.session_state["robot_last_error"] = ""
                    st.session_state["robot_last_message"] = (
                        f"Profile '{saved.profile_name}' saved cleanly. Open the laptop workstation to view features or run discovery."
                    )
                    st.rerun()
                else:
                    progress_ph = st.empty()
                    status_ph = st.empty()
                    _run_tinyfish_pipeline_from_robot(
                        db=db,
                        profile=saved,
                        resume_analysis=resume_analysis,
                        status_placeholder=status_ph,
                        progress_placeholder=progress_ph,
                    )
                    st.rerun()

        if robot_state == "completed":
            st.success(st.session_state.get("robot_last_message", "Completed."))
            last_run_obj = st.session_state.get("last_discovery_run")
            if last_run_obj and getattr(last_run_obj, "listings", None):
                for item in last_run_obj.listings[:4]:
                    st.markdown(
                        f"- **{item.role_title}** at **{item.company}** | "
                        f"Match: `{item.match_score}/100` | {item.location} | "
                        f"Status: `{item.verification_status}` | [Apply]({item.apply_url})"
                    )
            if st.button("Open Full-Screen Laptop Results Dashboard", type="primary", key="rb_open_laptop_after", use_container_width=True):
                on_open_laptop("Internship Results")
                st.rerun()

    st.markdown("</div>", unsafe_allow_html=True)
    return active_profile
