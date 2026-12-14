"""Monochrome architectural SVG icons for the AI Robot, Laptop, and Feature Dashboard."""

from __future__ import annotations

import html
import re


def _compact_svg(raw_svg: str) -> str:
    """Collapse inter-tag whitespace so inline SVG never triggers Markdown code blocks."""
    return re.sub(r">\s+<", "><", raw_svg).strip()


def get_robot_svg(state: str = "idle") -> str:
    """Return a friendly white futuristic inline SVG AI Robot with navy and cyan accents."""
    visor_fill = "#0f2942"
    accent_cyan = "#06b6d4" if state in ("speaking", "processing", "completed", "feedback") else "#0891b2"
    chest_border = "#06b6d4" if state == "completed" else "#0f2942"
    status_label = {
        "idle": "READY",
        "speaking": "ASKING",
        "processing": "RESEARCHING",
        "completed": "COMPLETE",
        "feedback": "RECORDED",
    }.get(state, "READY")

    if state == "speaking":
        visor_content = (
            '<rect class="tf-robot-voice-bar" x="33" y="40" width="4" height="12" fill="#06b6d4"/>'
            '<rect class="tf-robot-voice-bar" x="41" y="36" width="4" height="20" fill="#ffffff"/>'
            '<rect class="tf-robot-voice-bar" x="49" y="38" width="4" height="16" fill="#06b6d4"/>'
            '<rect class="tf-robot-voice-bar" x="57" y="36" width="4" height="20" fill="#ffffff"/>'
            '<rect class="tf-robot-voice-bar" x="65" y="40" width="4" height="12" fill="#06b6d4"/>'
        )
    elif state == "processing":
        visor_content = (
            '<rect x="30" y="43" width="44" height="6" fill="#1e293b"/>'
            '<rect class="tf-robot-scan" x="44" y="42" width="16" height="8" fill="#06b6d4"/>'
        )
    elif state == "completed":
        visor_content = '<polyline points="37,46 46,54 67,37" fill="none" stroke="#06b6d4" stroke-width="3.2"/>'
    elif state == "feedback":
        visor_content = (
            '<rect x="34" y="40" width="11" height="9" fill="#06b6d4"/>'
            '<rect x="59" y="40" width="11" height="9" fill="#06b6d4"/>'
            '<rect x="44" y="51" width="16" height="3" fill="#ffffff"/>'
        )
    else:
        visor_content = (
            '<rect x="34" y="41" width="12" height="8" fill="#06b6d4"/>'
            '<rect x="58" y="41" width="12" height="8" fill="#06b6d4"/>'
            '<rect x="45" y="52" width="14" height="2.5" fill="#e2e8f0"/>'
        )

    svg = f"""
    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 104 118" width="100" height="114" role="img" aria-label="AI Assistant Robot ({html.escape(status_label)})">
      <g class="tf-robot-head">
        <rect x="49" y="7" width="6" height="10" fill="#0f2942"/>
        <rect x="43" y="2" width="18" height="5" fill="{accent_cyan}"/>
        <rect x="19" y="17" width="66" height="48" fill="#ffffff" stroke="#0f2942" stroke-width="2.5"/>
        <rect x="13" y="30" width="6" height="22" fill="#0f2942"/>
        <rect x="85" y="30" width="6" height="22" fill="#0f2942"/>
        <rect x="14" y="36" width="4" height="10" fill="{accent_cyan}"/>
        <rect x="86" y="36" width="4" height="10" fill="{accent_cyan}"/>
        <rect x="26" y="26" width="52" height="31" fill="{visor_fill}" stroke="{accent_cyan}" stroke-width="1.5"/>
        {visor_content}
      </g>
      <rect x="44" y="65" width="16" height="8" fill="#cbd5e1" stroke="#0f2942" stroke-width="1.5"/>
      <rect x="22" y="73" width="60" height="38" fill="#ffffff" stroke="{chest_border}" stroke-width="2.5"/>
      <rect x="22" y="73" width="60" height="6" fill="#0f2942"/>
      <rect x="30" y="84" width="44" height="14" fill="#f8fafc" stroke="#0891b2" stroke-width="1.2"/>
      <text x="52" y="94" text-anchor="middle" font-family="sans-serif" font-size="7" font-weight="700" fill="#0f2942">{html.escape(status_label)}</text>
      <rect x="12" y="76" width="10" height="28" fill="#e2e8f0" stroke="#0f2942" stroke-width="1.8"/>
      <rect x="82" y="76" width="10" height="28" fill="#e2e8f0" stroke="#0f2942" stroke-width="1.8"/>
      <rect x="14" y="98" width="6" height="4" fill="{accent_cyan}"/>
      <rect x="84" y="98" width="6" height="4" fill="{accent_cyan}"/>
    </svg>
    """
    return _compact_svg(svg)


_FEATURE_SVGS = {
    "Home Dashboard": """
        <rect x="3" y="3" width="8" height="8" /><rect x="13" y="3" width="8" height="8" />
        <rect x="3" y="13" width="8" height="8" /><rect x="13" y="13" width="8" height="8" />
    """,
    "Student Profile": """
        <rect x="7" y="3" width="10" height="9" />
        <path d="M3 21v-5h18v5" />
    """,
    "Find Internships": """
        <rect x="3" y="3" width="13" height="13" />
        <line x1="16" y1="16" x2="21" y2="21" />
        <line x1="7" y1="9" x2="12" y2="9" />
    """,
    "Live Search Monitor": """
        <rect x="2" y="4" width="20" height="16" />
        <polyline points="5,13 9,9 13,15 17,8 19,11" />
    """,
    "Internship Results": """
        <rect x="3" y="4" width="18" height="16" />
        <line x1="7" y1="9" x2="17" y2="9" />
        <line x1="7" y1="13" x2="17" y2="13" />
        <line x1="7" y1="17" x2="13" y2="17" />
    """,
    "Internship Details": """
        <rect x="4" y="2" width="16" height="20" />
        <line x1="8" y1="7" x2="16" y2="7" />
        <line x1="8" y1="11" x2="16" y2="11" />
        <line x1="8" y1="15" x2="12" y2="15" />
    """,
    "Resume Intelligence": """
        <polygon points="4,2 15,2 20,7 20,22 4,22" />
        <polyline points="15,2 15,7 20,7" />
        <line x1="8" y1="12" x2="16" y2="12" />
        <line x1="8" y1="16" x2="14" y2="16" />
    """,
    "Skill Gap Dashboard": """
        <line x1="3" y1="20" x2="21" y2="20" />
        <rect x="5" y="11" width="3" height="9" />
        <rect x="10.5" y="6" width="3" height="14" />
        <rect x="16" y="3" width="3" height="17" />
    """,
    "Learning Roadmap": """
        <rect x="3" y="4" width="6" height="5" />
        <rect x="9" y="10" width="6" height="5" />
        <rect x="15" y="16" width="6" height="5" />
        <polyline points="6,9 6,12 9,12" />
        <polyline points="12,15 12,18 15,18" />
    """,
    "Application Tracker": """
        <rect x="3" y="3" width="5" height="18" />
        <rect x="9.5" y="3" width="5" height="13" />
        <rect x="16" y="3" width="5" height="16" />
    """,
    "Export & Reports": """
        <rect x="3" y="14" width="18" height="7" />
        <line x1="12" y1="3" x2="12" y2="14" />
        <polyline points="8,10 12,14 16,10" />
    """,
    "Settings & API Status": """
        <rect x="3" y="4" width="18" height="16" />
        <line x1="7" y1="9" x2="17" y2="9" />
        <line x1="7" y1="15" x2="17" y2="15" />
        <rect x="10" y="7" width="3" height="4" fill="#0f2942" />
        <rect x="13" y="13" width="3" height="4" fill="#0f2942" />
    """,
}


def get_feature_icon_svg(feature_name: str, size: int = 24) -> str:
    """Return a clean monochrome inline SVG icon for a laptop desktop feature tile."""
    inner = _FEATURE_SVGS.get(feature_name, _FEATURE_SVGS["Home Dashboard"])
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="{size}" height="{size}" fill="none" '
        f'stroke="#0f2942" stroke-width="1.8" stroke-linecap="square" stroke-linejoin="miter" '
        f'aria-hidden="true">{inner}</svg>'
    )
    return _compact_svg(svg)
