"""Local PDF, DOCX, and plain-text resume parsing with section segmentation."""

from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List

from docx import Document
from pypdf import PdfReader

from utils.security import validate_resume_upload


@dataclass
class ParsedResumeDocument:
    filename: str
    file_hash: str
    file_size_bytes: int
    raw_text: str
    sections: Dict[str, str] = field(default_factory=dict)


_SECTION_HEADERS = {
    "education": re.compile(r"^\s*(education|academic\s+background|academics|qualifications)\s*:?\s*$", re.I),
    "skills": re.compile(r"^\s*(technical\s+skills|skills|core\s+competencies|technologies|tech\s+stack)\s*:?\s*$", re.I),
    "projects": re.compile(r"^\s*(projects|academic\s+projects|personal\s+projects|key\s+projects)\s*:?\s*$", re.I),
    "experience": re.compile(
        r"^\s*(experience|work\s+experience|internship\s+experience|internships|employment|professional\s+experience)\s*:?\s*$",
        re.I,
    ),
    "certifications": re.compile(r"^\s*(certifications|certificates|licenses|courses)\s*:?\s*$", re.I),
    "achievements": re.compile(r"^\s*(achievements|honors|awards|publications|activities)\s*:?\s*$", re.I),
}


def compute_bytes_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:24]


def extract_text_from_bytes(filename: str, content: bytes, max_bytes: int = 10 * 1024 * 1024) -> ParsedResumeDocument:
    """Extract text locally from PDF, DOCX, or TXT bytes without external uploads."""
    ok, err = validate_resume_upload(filename, len(content), max_bytes=max_bytes)
    if not ok:
        raise ValueError(err)

    ext = Path(filename).suffix.lower()
    raw_text = ""

    if ext == ".pdf":
        try:
            reader = PdfReader(io.BytesIO(content))
            pages = [page.extract_text() or "" for page in reader.pages]
            raw_text = "\n".join(pages).strip()
        except Exception as exc:
            raise ValueError(f"Unable to parse PDF resume (file may be corrupted or encrypted): {exc}") from exc
    elif ext == ".docx":
        try:
            doc = Document(io.BytesIO(content))
            parts: List[str] = [p.text for p in doc.paragraphs if p.text and p.text.strip()]
            for table in doc.tables:
                for row in table.rows:
                    row_txt = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                    if row_txt:
                        parts.append(row_txt)
            raw_text = "\n".join(parts).strip()
        except Exception as exc:
            raise ValueError(f"Unable to parse DOCX resume (file may be corrupted): {exc}") from exc
    elif ext == ".txt":
        raw_text = content.decode("utf-8", errors="replace").strip()

    if not raw_text or len(raw_text) < 20:
        raise ValueError("No readable text could be extracted from the resume. Try pasting the resume text directly.")

    return ParsedResumeDocument(
        filename=filename,
        file_hash=compute_bytes_hash(content),
        file_size_bytes=len(content),
        raw_text=raw_text,
        sections=segment_resume_sections(raw_text),
    )


def parse_pasted_resume_text(text: str) -> ParsedResumeDocument:
    cleaned = (text or "").strip()
    if len(cleaned) < 20:
        raise ValueError("Pasted resume text is too short (at least 20 characters required).")
    raw_bytes = cleaned.encode("utf-8")
    return ParsedResumeDocument(
        filename="pasted_resume.txt",
        file_hash=compute_bytes_hash(raw_bytes),
        file_size_bytes=len(raw_bytes),
        raw_text=cleaned,
        sections=segment_resume_sections(cleaned),
    )


def segment_resume_sections(text: str) -> Dict[str, str]:
    """Segment extracted resume text into logical sections for evidence checking."""
    sections: Dict[str, List[str]] = {
        "header": [],
        "education": [],
        "skills": [],
        "projects": [],
        "experience": [],
        "certifications": [],
        "achievements": [],
    }
    current = "header"
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        matched_section = None
        for sec_name, pat in _SECTION_HEADERS.items():
            if pat.match(stripped):
                matched_section = sec_name
                break
        if matched_section:
            current = matched_section
            continue
        sections[current].append(stripped)

    return {k: "\n".join(v) for k, v in sections.items() if v}
