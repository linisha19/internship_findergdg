"""Modern SaaS CSS styling compatible with both light and dark Streamlit themes."""

from __future__ import annotations

import html
import streamlit as st

SAAS_CSS = """
<style>
:root {
    --tf-blue: #3b82f6;
    --tf-indigo: #6366f1;
    --tf-purple: #8b5cf6;
    --tf-gradient: linear-gradient(135deg, #2563eb 0%, #7c3aed 100%);
    --tf-surface: rgba(120, 130, 160, 0.08);
    --tf-border: rgba(120, 130, 160, 0.22);
}

.block-container {
    padding-top: 1.6rem;
    padding-bottom: 2.5rem;
    max-width: 1320px;
}

.tf-hero {
    background: var(--tf-gradient);
    border-radius: 16px;
    padding: 1.75rem 2rem;
    color: #ffffff;
    margin-bottom: 1.4rem;
    box-shadow: 0 10px 28px rgba(37, 99, 235, 0.18);
}

.tf-hero h1 {
    margin: 0 0 0.4rem 0;
    font-size: 1.85rem;
    font-weight: 700;
    letter-spacing: -0.02em;
    color: #ffffff;
}

.tf-hero p {
    margin: 0;
    opacity: 0.92;
    font-size: 1rem;
    color: #f8fafc;
}

.tf-card {
    background: var(--tf-surface);
    border: 1px solid var(--tf-border);
    border-radius: 14px;
    padding: 1.15rem 1.35rem;
    margin-bottom: 1rem;
    box-shadow: 0 4px 14px rgba(15, 23, 42, 0.05);
}

.tf-card-header {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 1rem;
    margin-bottom: 0.6rem;
}

.tf-title {
    font-size: 1.12rem;
    font-weight: 700;
    margin: 0;
}

.tf-subtitle {
    font-size: 0.92rem;
    opacity: 0.85;
    margin: 0.15rem 0 0 0;
}

.tf-score-pill {
    background: var(--tf-gradient);
    color: #ffffff;
    font-weight: 700;
    padding: 0.35rem 0.85rem;
    border-radius: 999px;
    font-size: 0.9rem;
    white-space: nowrap;
}

.tf-badge {
    display: inline-block;
    padding: 0.2rem 0.6rem;
    border-radius: 999px;
    font-size: 0.78rem;
    font-weight: 600;
    margin-right: 0.35rem;
    margin-bottom: 0.25rem;
    border: 1px solid transparent;
}

.tf-badge-open { background: rgba(16, 185, 129, 0.15); color: #10b981; border-color: rgba(16, 185, 129, 0.35); }
.tf-badge-closed { background: rgba(239, 68, 68, 0.15); color: #ef4444; border-color: rgba(239, 68, 68, 0.35); }
.tf-badge-unverified { background: rgba(245, 158, 11, 0.15); color: #f59e0b; border-color: rgba(245, 158, 11, 0.35); }
.tf-badge-eligible { background: rgba(59, 130, 246, 0.15); color: #3b82f6; border-color: rgba(59, 130, 246, 0.35); }
.tf-badge-purple { background: rgba(139, 92, 246, 0.15); color: #8b5cf6; border-color: rgba(139, 92, 246, 0.35); }
.tf-badge-neutral { background: rgba(100, 116, 139, 0.14); border-color: rgba(100, 116, 139, 0.3); }

.tf-kpi {
    background: var(--tf-surface);
    border: 1px solid var(--tf-border);
    border-radius: 12px;
    padding: 1rem 1.1rem;
    text-align: left;
}
.tf-kpi-label { font-size: 0.82rem; opacity: 0.78; margin-bottom: 0.25rem; }
.tf-kpi-value { font-size: 1.65rem; font-weight: 700; line-height: 1.15; }
</style>
"""


def inject_styles() -> None:
    st.markdown(SAAS_CSS, unsafe_allow_html=True)


def render_hero(title: str, subtitle: str) -> None:
    st.markdown(
        f"""
        <div class="tf-hero">
            <h1>{html.escape(title)}</h1>
            <p>{html.escape(subtitle)}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_kpi_card(label: str, value: str | int) -> None:
    st.markdown(
        f"""
        <div class="tf-kpi">
            <div class="tf-kpi-label">{html.escape(str(label))}</div>
            <div class="tf-kpi-value">{html.escape(str(value))}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def badge_html(text: str, variant: str = "neutral") -> str:
    cls = {
        "open": "tf-badge-open",
        "closed": "tf-badge-closed",
        "unverified": "tf-badge-unverified",
        "eligible": "tf-badge-eligible",
        "purple": "tf-badge-purple",
    }.get(variant, "tf-badge-neutral")
    return f'<span class="tf-badge {cls}">{html.escape(text)}</span>'
