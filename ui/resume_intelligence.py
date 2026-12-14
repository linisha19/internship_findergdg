"""Page 6: Resume Intelligence (Upload, Local Parsing, Evidence Classification, Edit & Confirm)."""

from __future__ import annotations

from typing import Optional

import streamlit as st

from config import get_config
from core.llm_client import LLMClient
from core.profile_parser import normalize_profile
from core.resume_analyser import ResumeAnalyser
from core.resume_parser import extract_text_from_bytes, parse_pasted_resume_text
from core.skill_extractor import deduplicate_skills, get_skill_category
from database.db import DatabaseManager
from database.models import ClassifiedSkill, ResumeAnalysisResult, StudentProfile
from ui.styles import render_hero
from utils.date_utils import utc_now_iso
from utils.validators import clean_string_list


def render_resume_intelligence(
    *,
    db: DatabaseManager,
    profile: Optional[StudentProfile],
    resume_analysis: Optional[ResumeAnalysisResult],
) -> Optional[ResumeAnalysisResult]:
    render_hero(
        "Resume Intelligence",
        "Local PDF/DOCX/text parsing, skill-evidence classification, manual review, and profile sync.",
    )

    if flash := st.session_state.pop("resume_flash_msg", None):
        st.success(flash)

    if not profile:
        st.warning("Create and save a Student Profile first so your resume analysis can be linked to it.")
        return resume_analysis

    cfg = get_config()
    tab_up, tab_paste = st.tabs(["Upload Resume (PDF / DOCX / TXT)", "Paste Resume Text"])

    parsed_doc = None
    with tab_up:
        uploaded = st.file_uploader(
            "Upload your resume (processed locally first; max 10 MB)",
            type=["pdf", "docx", "txt"],
        )
        if uploaded is not None:
            if st.button("Parse & Analyse Uploaded Resume", type="primary"):
                try:
                    raw_bytes = uploaded.getvalue()
                    parsed_doc = extract_text_from_bytes(uploaded.name, raw_bytes, max_bytes=cfg.max_resume_bytes)
                except ValueError as exc:
                    st.error(str(exc))

    with tab_paste:
        pasted = st.text_area("Paste your resume text here", height=180, placeholder="Education...\nSkills...\nProjects...\nExperience...")
        if st.button("Analyse Pasted Resume Text", type="primary"):
            try:
                parsed_doc = parse_pasted_resume_text(pasted)
            except ValueError as exc:
                st.error(str(exc))

    if parsed_doc is not None:
        # Invalidate old analysis automatically if content hash changed or user explicitly re-analysed.
        with st.spinner("Extracting profile & verifying skill evidence..."):
            llm = LLMClient(config=cfg, db=db)
            analyser = ResumeAnalyser(llm_client=llm)
            new_analysis = analyser.analyse(profile_id=profile.id, doc=parsed_doc)
            db.save_resume_analysis(new_analysis)
            resume_analysis = new_analysis
            if new_analysis.analysis_mode == "llm":
                st.session_state["resume_flash_msg"] = "Resume analysed with AI and local evidence verification. Review and confirm below."
            else:
                st.session_state["resume_flash_msg"] = (
                    "Resume analysed using deterministic local extraction (LLM_API_KEY not configured or unavailable). "
                    "Please review, edit if needed, and confirm below."
                )
            st.rerun()

    if not resume_analysis:
        st.info("No resume analysed for this profile yet. Upload a file or paste resume text above.")
        return None

    st.divider()
    c_meta, c_act = st.columns([2.5, 1])
    with c_meta:
        st.subheader(f"Analysed Resume: `{resume_analysis.filename}`")
        status_txt = "Confirmed for Matching" if resume_analysis.confirmed_by_user else "Pending Your Confirmation"
        st.caption(
            f"Status: **{status_txt}** | Mode: **{resume_analysis.analysis_mode}** | "
            f"Updated: `{resume_analysis.updated_at[:19]}` | Hash: `{resume_analysis.file_hash[:10]}`"
        )
    with c_act:
        if st.button("Remove / Replace Resume", use_container_width=True):
            db.delete_resume_analysis(profile.id)
            st.success("Previous resume analysis cleared.")
            st.rerun()

    # Skill evidence classification breakdown
    st.subheader("Skill Evidence Classification")
    demonstrated = [c for c in resume_analysis.classified_skills if c.evidence_status == "demonstrated"]
    partial = [c for c in resume_analysis.classified_skills if c.evidence_status == "partially_demonstrated"]
    listed_only = [c for c in resume_analysis.classified_skills if c.evidence_status == "listed_without_evidence"]
    not_found = [c for c in resume_analysis.classified_skills if c.evidence_status == "not_found"]

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Demonstrated (With Proof)", len(demonstrated))
    k2.metric("Partially Demonstrated", len(partial))
    k3.metric("Listed Without Evidence", len(listed_only))
    k4.metric("Not Found", len(not_found))

    with st.expander("Inspect Supporting Project / Experience Evidence", expanded=True):
        if demonstrated:
            st.markdown("**Demonstrated Skills:**")
            for cs in demonstrated:
                ev = "; ".join(cs.supporting_evidence) or "Project/experience context"
                st.markdown(f"- **{cs.skill}** ({cs.category}): _{ev}_")
        if partial:
            st.markdown("**Partially Demonstrated Skills:**")
            for cs in partial:
                st.markdown(f"- **{cs.skill}** ({cs.category}): _{'; '.join(cs.supporting_evidence)}_")
        if listed_only:
            st.markdown("**Listed Without Supporting Evidence (consider adding projects for these):**")
            st.write(", ".join(c.skill for c in listed_only))

    # Editable confirmation form
    with st.form("confirm_resume_form"):
        st.subheader("Review, Edit & Confirm Extracted Profile")
        ed_col1, ed_col2 = st.columns(2)
        with ed_col1:
            edu_edit = st.text_area("Education (one per line)", value="\n".join(resume_analysis.education), height=90)
            grad_edit = st.number_input(
                "Graduation Year",
                min_value=2018,
                max_value=2035,
                value=int(resume_analysis.graduation_year or profile.graduation_year or 2026),
                step=1,
            )
            skills_edit = st.text_area(
                "Technical Skills (comma separated)",
                value=", ".join(resume_analysis.technical_skills),
                height=100,
            )
        with ed_col2:
            certs_edit = st.text_input("Certifications (comma separated)", value=", ".join(resume_analysis.certifications))
            proj_edit = st.text_area(
                "Projects Summary (one per line)",
                value="\n".join(str(p.get("details") or p.get("title") or p) for p in resume_analysis.projects),
                height=100,
            )
            exp_edit = st.text_area(
                "Experience & Internships Summary (one per line)",
                value="\n".join(
                    str(e.get("details") or e.get("role") or e)
                    for e in [*resume_analysis.internship_experience, *resume_analysis.work_experience]
                ),
                height=90,
            )

        sync_to_profile = st.checkbox("Also sync confirmed skills, projects, and graduation year into my active Student Profile", value=True)
        confirm_btn = st.form_submit_button("Confirm Extracted Resume Profile", type="primary", use_container_width=True)

        if confirm_btn:
            updated_skills = deduplicate_skills(clean_string_list(skills_edit))
            existing_map = {c.skill.lower(): c for c in resume_analysis.classified_skills}
            new_classified = []
            for sk in updated_skills:
                if sk.lower() in existing_map:
                    new_classified.append(existing_map[sk.lower()])
                else:
                    new_classified.append(
                        ClassifiedSkill(
                            skill=sk,
                            category=get_skill_category(sk),
                            evidence_status="listed_without_evidence",
                            supporting_evidence=["Added manually during review"],
                            confidence=0.8,
                        )
                    )

            resume_analysis.education = [x.strip() for x in edu_edit.splitlines() if x.strip()]
            resume_analysis.graduation_year = int(grad_edit)
            resume_analysis.technical_skills = updated_skills
            resume_analysis.certifications = clean_string_list(certs_edit)
            resume_analysis.projects = [{"title": x[:80], "details": x} for x in proj_edit.splitlines() if x.strip()]
            exp_lines = [x.strip() for x in exp_edit.splitlines() if x.strip()]
            resume_analysis.internship_experience = [{"role": x[:80], "details": x} for x in exp_lines if "intern" in x.lower()]
            resume_analysis.work_experience = [{"role": x[:80], "details": x} for x in exp_lines if "intern" not in x.lower()]
            resume_analysis.classified_skills = new_classified
            resume_analysis.confirmed_by_user = True
            resume_analysis.updated_at = utc_now_iso()
            db.save_resume_analysis(resume_analysis)

            if sync_to_profile:
                merged_skills = deduplicate_skills([*profile.skills, *updated_skills])
                merged_projects = list(dict.fromkeys([*profile.academic_projects, *[p["details"] for p in resume_analysis.projects]]))
                merged_certs = list(dict.fromkeys([*profile.certifications, *resume_analysis.certifications]))
                updated_prof = normalize_profile(
                    {
                        **profile.model_dump(),
                        "skills": merged_skills,
                        "graduation_year": int(grad_edit),
                        "academic_projects": merged_projects,
                        "certifications": merged_certs,
                    },
                    existing_id=profile.id,
                )
                db.save_profile(updated_prof)

            st.session_state["resume_flash_msg"] = "Resume profile confirmed and ready for intelligent matching and gap analysis."
            st.rerun()

    return resume_analysis
