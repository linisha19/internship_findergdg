"""Resume intelligence analyser combining local extraction, skill proof classification, and optional LLM."""

from __future__ import annotations

import re
import uuid
from typing import Any, Dict, List, Optional

from core.llm_client import ClassifiedSkillsResponseSchema, ExtractedResumeSchema, LLMClient
from core.resume_parser import ParsedResumeDocument
from core.skill_extractor import (
    SKILL_CATALOG,
    classify_skills_against_evidence,
    deduplicate_skills,
    extract_skills_from_text,
    get_skill_category,
)
from database.models import ClassifiedSkill, ResumeAnalysisResult
from utils.date_utils import utc_now_iso


def _deterministic_extract_resume(doc: ParsedResumeDocument) -> Dict[str, Any]:
    text = doc.raw_text
    secs = doc.sections
    edu_lines = [ln.strip() for ln in secs.get("education", "").splitlines() if ln.strip()]
    if not edu_lines:
        edu_lines = [
            ln.strip()
            for ln in text.splitlines()
            if re.search(r"\b(b\.?tech|b\.?e\.?|bachelor|master|m\.?tech|b\.?sc|university|college|institute)\b", ln, re.I)
        ][:4]

    grad_years = [int(y) for y in re.findall(r"\b(202[0-9]|203[0-2])\b", secs.get("education", "") or text)]
    grad_year = max(grad_years) if grad_years else None

    all_skills = extract_skills_from_text(text)
    langs = [s for s in all_skills if get_skill_category(s) == "Programming Language"]
    frameworks = [s for s in all_skills if get_skill_category(s) == "Framework"]
    tools = [s for s in all_skills if get_skill_category(s) == "Tool"]

    cert_lines = [ln.strip(" •-") for ln in secs.get("certifications", "").splitlines() if ln.strip()][:8]
    ach_lines = [ln.strip(" •-") for ln in secs.get("achievements", "").splitlines() if ln.strip()][:8]

    proj_lines = [ln.strip(" •-") for ln in secs.get("projects", "").splitlines() if len(ln.strip()) > 6][:8]
    projects = [{"title": ln[:80], "details": ln} for ln in proj_lines]

    exp_lines = [ln.strip(" •-") for ln in secs.get("experience", "").splitlines() if len(ln.strip()) > 6][:8]
    internships = [{"role": ln[:80], "details": ln} for ln in exp_lines if "intern" in ln.lower()]
    work_exp = [{"role": ln[:80], "details": ln} for ln in exp_lines if "intern" not in ln.lower()]

    return {
        "education": edu_lines,
        "graduation_year": grad_year,
        "technical_skills": all_skills,
        "programming_languages": langs,
        "frameworks": frameworks,
        "tools": tools,
        "certifications": cert_lines,
        "projects": projects,
        "work_experience": work_exp,
        "internship_experience": internships,
        "achievements": ach_lines,
    }


class ResumeAnalyser:
    """Extracts structured student profile and skill-evidence classifications from resumes."""

    def __init__(self, llm_client: Optional[LLMClient] = None) -> None:
        self.llm_client = llm_client

    def analyse(self, *, profile_id: str, doc: ParsedResumeDocument) -> ResumeAnalysisResult:
        now = utc_now_iso()
        det = _deterministic_extract_resume(doc)
        analysis_mode = "deterministic"

        if self.llm_client and self.llm_client.is_configured:
            llm_res = self.llm_client.extract_resume_structured(doc.raw_text)
            if llm_res.ok and isinstance(llm_res.data, ExtractedResumeSchema):
                data = llm_res.data
                analysis_mode = "llm"
                det["education"] = data.education or det["education"]
                det["graduation_year"] = data.graduation_year or det["graduation_year"]
                det["programming_languages"] = deduplicate_skills(data.programming_languages or det["programming_languages"])
                det["frameworks"] = deduplicate_skills(data.frameworks or det["frameworks"])
                det["tools"] = deduplicate_skills(data.tools or det["tools"])
                det["technical_skills"] = deduplicate_skills(
                    [
                        *(data.technical_skills or []),
                        *det["programming_languages"],
                        *det["frameworks"],
                        *det["tools"],
                        *det["technical_skills"],
                    ]
                )
                det["certifications"] = data.certifications or det["certifications"]
                det["projects"] = [p.model_dump() if hasattr(p, "model_dump") else p for p in data.projects] or det["projects"]
                det["work_experience"] = [w.model_dump() if hasattr(w, "model_dump") else w for w in data.work_experience] or det["work_experience"]
                det["internship_experience"] = [i.model_dump() if hasattr(i, "model_dump") else i for i in data.internship_experience] or det["internship_experience"]
                det["achievements"] = data.achievements or det["achievements"]

        projects_txt = "\n".join(
            [doc.sections.get("projects", ""), *[str(p.get("details", p.get("title", ""))) for p in det["projects"]]]
        )
        exp_txt = "\n".join(
            [
                doc.sections.get("experience", ""),
                *[str(e.get("details", e.get("role", ""))) for e in det["work_experience"]],
                *[str(e.get("details", e.get("role", ""))) for e in det["internship_experience"]],
            ]
        )
        course_txt = doc.sections.get("education", "") + "\n" + "\n".join(det["certifications"])

        classified = classify_skills_against_evidence(
            skills=det["technical_skills"],
            projects_text=projects_txt,
            experience_text=exp_txt,
            coursework_text=course_txt,
            full_resume_text=doc.raw_text,
        )

        # Refine skill evidence classification via LLM when available.
        if self.llm_client and self.llm_client.is_configured and det["technical_skills"]:
            cls_res = self.llm_client.classify_resume_skills(doc.raw_text, det["technical_skills"][:30])
            if cls_res.ok and isinstance(cls_res.data, ClassifiedSkillsResponseSchema) and cls_res.data.classified_skills:
                llm_map = {item.skill.lower(): item for item in cls_res.data.classified_skills}
                for idx, cs in enumerate(classified):
                    match = llm_map.get(cs.skill.lower())
                    if match and match.evidence_status in {
                        "demonstrated",
                        "partially_demonstrated",
                        "listed_without_evidence",
                        "not_found",
                    }:
                        classified[idx] = ClassifiedSkill(
                            skill=cs.skill,
                            category=match.category or cs.category,
                            evidence_status=match.evidence_status,
                            supporting_evidence=match.supporting_evidence or cs.supporting_evidence,
                            confidence=float(match.confidence),
                        )

        return ResumeAnalysisResult(
            id=f"res_{uuid.uuid4().hex[:12]}",
            profile_id=profile_id,
            filename=doc.filename,
            file_hash=doc.file_hash,
            file_size_bytes=doc.file_size_bytes,
            extracted_text_preview=doc.raw_text[:2000],
            education=det["education"],
            graduation_year=det["graduation_year"],
            technical_skills=det["technical_skills"],
            programming_languages=det["programming_languages"],
            frameworks=det["frameworks"],
            tools=det["tools"],
            certifications=det["certifications"],
            projects=det["projects"],
            work_experience=det["work_experience"],
            internship_experience=det["internship_experience"],
            achievements=det["achievements"],
            classified_skills=classified,
            confirmed_by_user=False,
            analysis_mode=analysis_mode,
            created_at=now,
            updated_at=now,
        )
