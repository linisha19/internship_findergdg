"""UI component for 'Receive Your Results via Email' with validation, explicit consent, and retry."""

from __future__ import annotations

from typing import List, Optional

import streamlit as st

from config import get_config
from core.email_service import EmailService, compute_email_fingerprint, is_valid_recipient_email
from core.gap_analysis import analyze_overall_skill_gaps, compute_gap_fingerprint
from core.learning_roadmap import LearningRoadmapGenerator
from database.db import DatabaseManager
from database.models import InternshipListing, ResumeAnalysisResult, StudentProfile


def render_email_delivery_section(
    *,
    db: DatabaseManager,
    profile: Optional[StudentProfile],
    listings: List[InternshipListing],
    resume_analysis: Optional[ResumeAnalysisResult] = None,
    key_prefix: str = "email_dlv",
) -> None:
    """Display the 'Receive Your Results via Email' workflow below results."""
    st.divider()
    with st.container(border=True):
        st.subheader("Receive Your Results via Email")
        st.write(
            "Receive a formatted summary of your discovered TinyFish internships, match scores, "
            "eligibility details, skill gap findings, clickable application links, and learning roadmap."
        )

        cfg = get_config()
        if not listings:
            st.caption("Run a TinyFish discovery search first so actual findings can be included in the email.")
            return

        if not cfg.has_email_config:
            st.warning(cfg.email_config_guidance())

        want_email = st.checkbox(
            "Yes, I would like to receive my complete results via email",
            key=f"{key_prefix}_opt_in",
        )
        if not want_email:
            return

        default_email = profile.email if (profile and profile.email) else ""
        recipient = st.text_input(
            "Recipient Email Address *",
            value=default_email,
            placeholder="student@university.edu",
            key=f"{key_prefix}_address",
        )
        consent = st.checkbox(
            "I confirm and consent to receive my TinyFish internship research findings and roadmap at the email address above.",
            key=f"{key_prefix}_consent",
        )

        sent_set: set[str] = st.session_state.setdefault("email_sent_fingerprints", set())
        fp = compute_email_fingerprint(recipient, listings, profile) if recipient.strip() else ""
        already_sent = bool(fp and fp in sent_set)
        allow_resend = False
        if already_sent:
            st.info(f"These results were already emailed to {recipient.strip()}.")
            allow_resend = st.checkbox("Send again anyway", key=f"{key_prefix}_resend_confirm")

        send_label = "Retry Sending Email" if st.session_state.get(f"{key_prefix}_last_failed") else "Send Results Email"
        if st.button(send_label, type="primary", key=f"{key_prefix}_send_btn", use_container_width=True):
            ok_fmt, fmt_err = is_valid_recipient_email(recipient)
            if not ok_fmt:
                st.error(fmt_err)
                return
            if not consent:
                st.error("Please check the consent box before sending your results via email.")
                return
            if already_sent and not allow_resend:
                st.warning("Duplicate send prevented. Check 'Send again anyway' if you wish to resend.")
                return

            with st.spinner("Sending formatted TinyFish findings email..."):
                gap_report = None
                roadmap = None
                if profile:
                    gap_fp = compute_gap_fingerprint(profile, listings[:15], resume_analysis)
                    gap_report = db.get_gap_analysis(profile.id, fingerprint=gap_fp) or analyze_overall_skill_gaps(
                        profile, listings, resume_analysis, top_n=15
                    )
                    roadmap = db.get_learning_roadmap(profile.id, fingerprint=gap_fp) or LearningRoadmapGenerator().generate(
                        profile=profile, gap_report=gap_report
                    )

                svc = EmailService(config=cfg, db=db)
                res = svc.send_results_email(
                    recipient_email=recipient,
                    consent_given=consent,
                    profile=profile,
                    listings=listings,
                    gap_report=gap_report,
                    roadmap=roadmap,
                    allow_duplicate=allow_resend,
                )
                if res.ok:
                    st.session_state[f"{key_prefix}_last_failed"] = False
                    sent_set.add(fp)
                    st.success(res.message)
                else:
                    st.session_state[f"{key_prefix}_last_failed"] = True
                    st.error(f"{res.error_message} Please verify your email or server configuration and try again.")
