"""Strict minimalist SaaS CSS styling: sharp square corners, restrained navy/slate palette, no gradients."""

from __future__ import annotations

import html
import streamlit as st

SAAS_CSS = """
<style>
:root {
    --tf-navy: #0f2942;
    --tf-blue: #1e40af;
    --tf-cyan: #0891b2;
    --tf-cyan-bright: #06b6d4;
    --tf-cyan-soft: #ecfeff;
    --tf-slate: #334155;
    --tf-muted: #64748b;
    --tf-border: #cbd5e1;
    --tf-silver: #e2e8f0;
    --tf-silver-dark: #94a3b8;
    --tf-surface: #ffffff;
    --tf-bg: #f8fafc;
}

/* Global sharp-corner enforcement across Streamlit widgets */
.stApp, .main, [data-testid="stSidebar"],
div.stButton > button,
div.stLinkButton > a,
div.stDownloadButton > button,
div.stFormSubmitButton > button,
[data-testid="stExpander"],
[data-baseweb="input"] > div,
[data-baseweb="textarea"] > div,
[data-baseweb="select"] > div,
[data-baseweb="tag"],
[data-testid="stAlert"],
[data-testid="stMetric"],
[data-baseweb="tab-list"] button,
[data-testid="stFileUploader"] section {
    border-radius: 0px !important;
}

div.stButton > button,
div.stLinkButton > a,
div.stDownloadButton > button,
div.stFormSubmitButton > button {
    border: 1px solid var(--tf-navy) !important;
    font-weight: 600 !important;
    transition: background-color 0.15s ease, color 0.15s ease, border-color 0.15s ease !important;
}

div.stButton > button:focus-visible,
div.stLinkButton > a:focus-visible,
div.stDownloadButton > button:focus-visible {
    outline: 2px solid var(--tf-blue) !important;
    outline-offset: 2px !important;
}

.block-container {
    padding-top: 1.15rem;
    padding-bottom: 2.25rem;
    max-width: 1440px;
}

.tf-hero {
    background-color: var(--tf-navy);
    border: 1px solid var(--tf-navy);
    border-bottom: 3px solid var(--tf-cyan-bright);
    border-radius: 0px;
    padding: 1.25rem 1.55rem;
    color: #ffffff;
    margin-bottom: 1.15rem;
}

.tf-hero h1 {
    margin: 0 0 0.35rem 0;
    font-size: 1.65rem;
    font-weight: 700;
    letter-spacing: -0.01em;
    color: #ffffff;
}

.tf-hero p {
    margin: 0;
    font-size: 0.95rem;
    color: #e2e8f0;
}

.tf-card {
    background-color: var(--tf-surface);
    border: 1px solid var(--tf-border);
    border-left: 4px solid var(--tf-navy);
    border-radius: 0px;
    padding: 1.05rem 1.25rem;
    margin-bottom: 0.9rem;
    color: #0f172a;
}

.tf-card-header {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 1rem;
    margin-bottom: 0.5rem;
}

.tf-title {
    font-size: 1.08rem;
    font-weight: 700;
    margin: 0;
    color: #0f172a;
}

.tf-subtitle {
    font-size: 0.9rem;
    color: var(--tf-slate);
    margin: 0.15rem 0 0 0;
}

.tf-score-box {
    background-color: var(--tf-navy);
    color: #ffffff;
    font-weight: 700;
    padding: 0.32rem 0.75rem;
    border-radius: 0px;
    font-size: 0.86rem;
    white-space: nowrap;
    border: 1px solid var(--tf-navy);
}

.tf-badge {
    display: inline-block;
    padding: 0.18rem 0.55rem;
    border-radius: 0px;
    font-size: 0.76rem;
    font-weight: 600;
    margin-right: 0.35rem;
    margin-bottom: 0.25rem;
    border: 1px solid var(--tf-border);
    background-color: #f8fafc;
    color: #0f172a;
}

.tf-badge-open { background-color: #f1f5f9; color: #0f2942; border-color: #0f2942; }
.tf-badge-closed { background-color: #f8fafc; color: #475569; border-color: #94a3b8; text-decoration: line-through; }
.tf-badge-unverified { background-color: #f8fafc; color: #334155; border-color: #64748b; }
.tf-badge-eligible { background-color: #eff6ff; color: #1e40af; border-color: #1e40af; }
.tf-badge-slate { background-color: #f1f5f9; color: #334155; border-color: #cbd5e1; }

.tf-kpi {
    background-color: var(--tf-surface);
    border: 1px solid var(--tf-border);
    border-top: 3px solid var(--tf-navy);
    border-radius: 0px;
    padding: 0.9rem 1rem;
    text-align: left;
    color: #0f172a;
}
.tf-kpi-label { font-size: 0.78rem; color: var(--tf-muted); text-transform: uppercase; letter-spacing: 0.04em; margin-bottom: 0.25rem; }
.tf-kpi-value { font-size: 1.5rem; font-weight: 700; line-height: 1.15; color: var(--tf-navy); }

/* ---------------- Interactive Robot Assistant ---------------- */
.tf-robot-panel {
    background-color: #ffffff;
    border: 1px solid var(--tf-border);
    border-top: 4px solid var(--tf-navy);
    padding: 1.25rem;
    color: #0f172a;
}

.tf-robot-stage {
    display: flex;
    align-items: center;
    gap: 1.25rem;
    padding: 0.95rem 1.05rem;
    background-color: #f8fafc;
    border: 1px solid var(--tf-border);
    border-left: 4px solid var(--tf-cyan);
    margin-bottom: 1rem;
}

.tf-robot-svg-wrap {
    width: 116px;
    min-width: 116px;
    height: 128px;
    display: flex;
    align-items: center;
    justify-content: center;
    background-color: #ffffff;
    border: 1px solid var(--tf-navy);
    overflow: hidden;
    flex-shrink: 0;
}

.tf-robot-state-idle .tf-robot-head {
    animation: tf-idle-bob 3.2s ease-in-out infinite;
}
.tf-robot-state-speaking .tf-robot-voice-bar {
    transform-box: fill-box;
    transform-origin: center;
    animation: tf-speak-wave 0.65s ease-in-out infinite alternate;
}
.tf-robot-state-processing .tf-robot-scan {
    animation: tf-process-scan 1.1s linear infinite;
}
.tf-robot-state-completed .tf-robot-panel,
.tf-robot-state-completed .tf-robot-svg-wrap {
    border-color: var(--tf-cyan);
}
.tf-robot-state-feedback .tf-robot-stage {
    border-left: 4px solid var(--tf-cyan-bright);
}

@keyframes tf-idle-bob {
    0%, 100% { transform: translateY(0px); }
    50% { transform: translateY(-2px); }
}
@keyframes tf-speak-wave {
    0% { transform: scaleY(0.45); transform-origin: center; }
    100% { transform: scaleY(1.15); transform-origin: center; }
}
@keyframes tf-process-scan {
    0% { transform: translateX(-18px); }
    100% { transform: translateX(18px); }
}

.tf-robot-bubble {
    background-color: #ffffff;
    border: 1px solid var(--tf-navy);
    border-left: 4px solid var(--tf-cyan);
    padding: 0.95rem 1.1rem;
    margin-bottom: 0.9rem;
    color: #0f172a;
}

.tf-progress-track {
    width: 100%;
    height: 8px;
    background-color: #e2e8f0;
    border: 1px solid var(--tf-border);
    margin: 0.5rem 0 0.85rem 0;
}
.tf-progress-fill {
    height: 100%;
    background-color: var(--tf-cyan);
    transition: width 0.25s ease;
}

/* ---------------- Interactive Modern Silver Laptop Workspace ---------------- */
.tf-laptop-preview {
    background-color: #e2e8f0;
    border: 2px solid #94a3b8;
    border-top: 3px solid #cbd5e1;
    padding: 0.55rem 0.7rem 0.7rem 0.7rem;
    color: #0f2942;
}
.tf-laptop-bezel-top {
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-size: 0.72rem;
    font-weight: 700;
    color: #334155;
    margin-bottom: 0.4rem;
    letter-spacing: 0.04em;
}
.tf-laptop-cam {
    display: inline-block;
    width: 7px;
    height: 7px;
    background-color: #0f2942;
    border: 1px solid #06b6d4;
    margin-right: 6px;
}
.tf-laptop-screen-mini {
    background-color: #ffffff;
    border: 2px solid #0f2942;
    padding: 0.85rem;
    color: #0f172a;
}
.tf-laptop-screen-topbar {
    background-color: #0f2942;
    color: #ffffff;
    padding: 0.45rem 0.65rem;
    font-weight: 700;
    font-size: 0.88rem;
    display: flex;
    justify-content: space-between;
    align-items: center;
    border-bottom: 2px solid #06b6d4;
    margin: -0.85rem -0.85rem 0.7rem -0.85rem;
}
.tf-laptop-hinge {
    height: 6px;
    background-color: #64748b;
    border-left: 2px solid #475569;
    border-right: 2px solid #475569;
    width: 92%;
    margin: 0 auto;
}
.tf-laptop-base {
    height: 16px;
    background-color: #cbd5e1;
    border: 2px solid #94a3b8;
    border-top: 1px solid #e2e8f0;
    margin-bottom: 0.75rem;
    display: flex;
    justify-content: center;
    align-items: center;
}
.tf-laptop-notch {
    width: 54px;
    height: 4px;
    background-color: #64748b;
}

.tf-desktop-shell {
    border: 2px solid #0f2942;
    background-color: #ffffff;
    margin-bottom: 0.85rem;
}
.tf-desktop-taskbar {
    background-color: #0f2942;
    color: #ffffff;
    padding: 0.75rem 1.15rem;
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 0.75rem;
    border-bottom: 3px solid #06b6d4;
}
.tf-desktop-status-bar {
    background-color: #f8fafc;
    color: #0f2942;
    padding: 0.5rem 1.15rem;
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 0.75rem;
    font-size: 0.82rem;
    border-top: 1px solid #cbd5e1;
}
.tf-desktop-tile {
    background-color: #f8fafc;
    border: 1px solid var(--tf-border);
    border-top: 3px solid var(--tf-navy);
    padding: 0.9rem;
    min-height: 122px;
    color: #0f172a;
    margin-bottom: 0.45rem;
}
.tf-desktop-tile-active {
    background-color: var(--tf-cyan-soft);
    border-color: var(--tf-cyan);
    border-top: 3px solid var(--tf-cyan);
}
.tf-desktop-tile-title {
    font-weight: 700;
    font-size: 0.96rem;
    color: #0f2942;
    margin: 0.45rem 0 0.2rem 0;
}
.tf-desktop-tile-desc {
    font-size: 0.82rem;
    color: #475569;
    line-height: 1.35;
}
.tf-asset-frame {
    border: 1px solid var(--tf-border);
    border-top: 3px solid var(--tf-cyan);
    background-color: #f8fafc;
    padding: 0.65rem;
    margin-bottom: 0.9rem;
}

@media (max-width: 900px) {
    .tf-robot-stage {
        flex-direction: column;
        align-items: flex-start;
    }
    .tf-card-header {
        flex-direction: column;
    }
}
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
        "purple": "tf-badge-slate",
        "slate": "tf-badge-slate",
    }.get(variant, "tf-badge-slate")
    return f'<span class="tf-badge {cls}">{html.escape(text)}</span>'
