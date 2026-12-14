"""Export utilities for CSV, JSON, Gap Analysis reports, and Learning Roadmaps."""

from __future__ import annotations

import csv
import io
import json
from typing import Any, Dict, List

import pandas as pd

from utils.date_utils import utc_now_iso


def _flatten_for_csv(row: Dict[str, Any]) -> Dict[str, Any]:
    flat: Dict[str, Any] = {}
    for k, v in row.items():
        if isinstance(v, list):
            flat[k] = " | ".join(str(x) for x in v)
        elif isinstance(v, dict):
            flat[k] = json.dumps(v, ensure_ascii=False)
        else:
            flat[k] = v
    return flat


def export_records_to_csv(records: List[Dict[str, Any]], columns: List[str] | None = None) -> str:
    """Serialize a list of records to UTF-8 CSV, safely handling empty lists and special chars."""
    if not records:
        if columns:
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(columns)
            return buf.getvalue()
        return ""

    flat_rows = [_flatten_for_csv(r) for r in records]
    df = pd.DataFrame(flat_rows)
    if columns:
        for col in columns:
            if col not in df.columns:
                df[col] = ""
        df = df[columns]
    return df.to_csv(index=False, quoting=csv.QUOTE_MINIMAL)


def export_records_to_json(records: List[Dict[str, Any]], *, metadata: Dict[str, Any] | None = None) -> str:
    """Serialize records with export metadata to formatted JSON."""
    payload = {
        "exported_at": utc_now_iso(),
        "total_records": len(records),
        "metadata": metadata or {},
        "records": records,
    }
    return json.dumps(payload, indent=2, ensure_ascii=False, default=str)


def export_gap_report_markdown(gap_report: Dict[str, Any], profile_name: str = "Student") -> str:
    """Render a structured Resume Skill Gap Report in Markdown."""
    if not gap_report:
        return "# Resume Skill Gap Report\n\nNo skill gap analysis data available yet.\n"

    lines = [
        "# Resume Skill Gap Report",
        f"- **Candidate:** {profile_name or 'Student'}",
        f"- **Generated At:** {gap_report.get('generated_at', utc_now_iso())}",
        f"- **Internships Analysed:** {gap_report.get('internships_analysed', 0)}",
        "",
        "## Skill Inventory Summary",
        f"- **Demonstrated Skills:** {', '.join(gap_report.get('possessed_skills', [])) or 'None identified'}",
        f"- **Partially Demonstrated / Needs Proof:** {', '.join(gap_report.get('skills_to_improve', [])) or 'None'}",
        f"- **Missing High-Priority Skills:** {', '.join(gap_report.get('high_priority_missing', [])) or 'None'}",
        f"- **Missing Medium-Priority Skills:** {', '.join(gap_report.get('medium_priority_missing', [])) or 'None'}",
        f"- **Missing Low-Priority Skills:** {', '.join(gap_report.get('low_priority_missing', [])) or 'None'}",
        "",
        "## Prioritised Skill Gaps",
    ]
    for item in gap_report.get("prioritised_gaps", []):
        lines.append(
            f"- **{item.get('skill')}** [{item.get('priority', 'MEDIUM')}] — "
            f"Requested in {item.get('frequency', 0)} internship(s) "
            f"(Required: {item.get('mandatory_count', 0)}, Preferred: {item.get('preferred_count', 0)}), "
            f"Current evidence: {item.get('current_evidence', 'Not found')}"
        )

    readiness = gap_report.get("readiness_summaries", [])
    if readiness:
        lines.extend(["", "## Internship Readiness Breakdown"])
        for r in readiness:
            lines.append(
                f"- **{r.get('company', '')} — {r.get('role_title', '')}**: "
                f"{r.get('readiness_score', 0)}/100 | Eligibility: {r.get('eligibility_status', 'Unclear')} | "
                f"Missing mandatory: {', '.join(r.get('missing_mandatory_skills', [])) or 'None'}"
            )
    return "\n".join(lines) + "\n"


def export_roadmap_markdown(roadmap: Dict[str, Any], profile_name: str = "Student") -> str:
    """Render a Personalised Learning Roadmap in Markdown."""
    if not roadmap or not roadmap.get("items"):
        return "# Personalised Learning Roadmap\n\nNo learning roadmap items generated yet.\n"

    lines = [
        "# Personalised Learning Roadmap",
        f"- **Candidate:** {profile_name or 'Student'}",
        f"- **Generated At:** {roadmap.get('generated_at', utc_now_iso())}",
        f"- **Mode:** {roadmap.get('generation_mode', 'LLM + Deterministic')}",
        "",
        "> Note: All learning durations are estimates and depend on prior background.",
        "",
    ]
    for idx, item in enumerate(roadmap.get("items", []), start=1):
        lines.extend(
            [
                f"## {idx}. {item.get('skill')} ({item.get('priority', 'MEDIUM')} PRIORITY)",
                f"- **Estimated Learning Duration (Estimate):** {item.get('estimated_duration', 'Estimate: 2-3 weeks')}",
                f"- **Current Evidence:** {item.get('current_evidence', 'Not found')}",
                f"- **Why It Matters:** {item.get('why_it_matters', '')}",
                f"- **Relevant Internships:** {', '.join(item.get('relevant_internships', [])) or 'Multiple discovered listings'}",
                f"- **Suggested Portfolio Project:** {item.get('suggested_project', '')}",
                "- **Practical Exercises:**",
            ]
        )
        for ex in item.get("practical_exercises", []):
            lines.append(f"  - {ex}")
        lines.append("- **Recommended Resources:**")
        for res in item.get("learning_resources", []):
            lines.append(f"  - {res}")
        lines.append("")
    return "\n".join(lines)
