"""Tests for resume parsing, skill extraction, evidence classification, and invalidation."""

import io
import pytest
from docx import Document

from core.resume_analyser import ResumeAnalyser
from core.resume_parser import extract_text_from_bytes, parse_pasted_resume_text
from core.skill_extractor import canonicalize_skill


def test_docx_resume_parsing_and_skill_evidence_classification():
    doc = Document()
    doc.add_paragraph("Education")
    doc.add_paragraph("B.Tech in Computer Science, 2027")
    doc.add_paragraph("Technical Skills")
    doc.add_paragraph("Python, Linux, Docker, Kubernetes, SQL, Wireshark")
    doc.add_paragraph("Projects")
    doc.add_paragraph("Built an automated OSINT collector using Python and SQL on Linux servers.")
    doc.add_paragraph("Experience")
    doc.add_paragraph("Security Research Intern - Analyzed network traffic with Wireshark.")

    buf = io.BytesIO()
    doc.save(buf)
    parsed = extract_text_from_bytes("resume.docx", buf.getvalue())
    assert "B.Tech in Computer Science" in parsed.raw_text

    analyser = ResumeAnalyser(llm_client=None)
    result = analyser.analyse(profile_id="prof_1", doc=parsed)

    status_map = {c.skill: c.evidence_status for c in result.classified_skills}
    assert status_map["Python"] == "demonstrated"
    assert status_map["Wireshark"] == "demonstrated"
    # Docker and Kubernetes were only listed in skills without project/experience proof
    assert status_map["Docker"] == "listed_without_evidence"
    assert status_map["Kubernetes"] == "listed_without_evidence"
    assert result.graduation_year == 2027


def test_corrupted_and_unsupported_resume_handling():
    with pytest.raises(ValueError, match="Unsupported"):
        extract_text_from_bytes("resume.exe", b"MZ1234567890")

    with pytest.raises(ValueError, match="Unable to parse PDF"):
        extract_text_from_bytes("broken.pdf", b"not a valid pdf header at all")


def test_pasted_resume_hash_changes_on_update():
    d1 = parse_pasted_resume_text("Education\nB.Tech CS 2027\nSkills\nPython\nProjects\nBuilt Python CLI.")
    d2 = parse_pasted_resume_text("Education\nB.Tech CS 2027\nSkills\nPython, Docker\nProjects\nBuilt Docker CLI.")
    assert d1.file_hash != d2.file_hash
    assert canonicalize_skill("k8s") == "Kubernetes"
    assert canonicalize_skill("postgres") == "PostgreSQL"
