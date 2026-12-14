"""Server-side email delivery service for TinyFish internship findings, gap reports, and roadmaps."""

from __future__ import annotations

import hashlib
import html
import re
import smtplib
import ssl
import time
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Any, Dict, List, Optional

import requests

from config import AppConfig, get_config
from database.db import DatabaseManager
from database.models import InternshipListing, StudentProfile
from utils.date_utils import utc_now_iso
from utils.logger import get_logger, redact_secrets
from utils.validators import validate_email

logger = get_logger(__name__)

_STRICT_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


@dataclass
class EmailDeliveryResult:
    ok: bool
    recipient: str = ""
    provider: str = ""
    message: str = ""
    error_message: str = ""
    duration_ms: int = 0


def is_valid_recipient_email(email: str) -> tuple[bool, str]:
    """Validate a required recipient email address."""
    cleaned = (email or "").strip()
    if not cleaned:
        return False, "Please enter an email address."
    ok, err = validate_email(cleaned)
    if not ok or not _STRICT_EMAIL_RE.match(cleaned):
        return False, err or "Please enter a valid email address (for example, name@example.com)."
    return True, ""


def build_results_email_content(
    *,
    profile: Optional[StudentProfile],
    listings: List[InternshipListing],
    gap_report: Optional[Dict[str, Any]] = None,
    roadmap: Optional[Dict[str, Any]] = None,
) -> tuple[str, str, str]:
    """Build (subject, plain_text_body, responsive_html_body) from actual TinyFish findings."""
    candidate_label = (profile.full_name or profile.profile_name) if profile else "Student"
    subject = f"TinyFish Internship Finder Results for {candidate_label} ({len(listings)} Opportunities)"

    # Plain-text representation
    txt_lines = [
        "TINYFISH INTERNSHIP FINDER: PERSONALIZED RESEARCH SUMMARY",
        f"Generated: {utc_now_iso()}",
        "",
        "1. PROFILE & RESEARCH SUMMARY",
        f"- Profile: {candidate_label}",
    ]
    if profile:
        txt_lines.extend(
            [
                f"- Qualification: {profile.degree or 'Not stated'} (Grad Year: {profile.graduation_year or 'Not stated'})",
                f"- Skills: {', '.join(profile.skills) or 'None listed'}",
                f"- Target Roles: {', '.join(profile.preferred_roles) or 'None listed'}",
                f"- Preferred Domains: {', '.join(profile.preferred_domains) or 'Any'}",
                f"- Discovery Mode: {profile.search_mode}",
            ]
        )

    txt_lines.extend(["", f"2. DISCOVERED INTERNSHIPS ({len(listings)} total, top 10 shown)"])
    if not listings:
        txt_lines.append("No internship listings were discovered in this session.")
    else:
        for idx, item in enumerate(listings[:10], start=1):
            apply_link = item.apply_url or item.preferred_source or item.source_url
            orig_link = item.preferred_source or item.source_url
            elig_extra = f" | Details: {item.eligibility}" if item.eligibility and item.eligibility != "Not stated" else ""
            grad_extra = (
                f" | Grad Years: {', '.join(item.graduation_year_requirements)}"
                if item.graduation_year_requirements
                else ""
            )
            txt_lines.extend(
                [
                    f"{idx}. {item.role_title} at {item.company}",
                    f"   Match Score: {item.match_score}/100 | Status: {item.verification_status} | Eligibility: {item.eligibility_status}{elig_extra}{grad_extra}",
                    f"   Location: {item.location} ({item.work_mode}) | Duration: {item.duration} | Stipend: {item.stipend} | Deadline: {item.deadline}",
                    f"   Matched Skills: {', '.join(item.matched_skills) or 'None'} | Missing: {', '.join(item.missing_skills) or 'None'}",
                    f"   Rationale: {item.match_rationale}",
                    f"   Apply Link: {apply_link or 'Not available'}",
                    f"   Source Link: {orig_link or 'Not available'}",
                ]
            )

    if gap_report:
        txt_lines.extend(
            [
                "",
                "3. ACADEMIC & SKILL GAP FINDINGS",
                f"- Demonstrated Skills: {', '.join(gap_report.get('possessed_skills', [])) or 'None'}",
                f"- Needs Proof / Partial: {', '.join(gap_report.get('skills_to_improve', [])) or 'None'}",
                f"- High-Priority Missing Skills: {', '.join(gap_report.get('high_priority_missing', [])) or 'None'}",
                f"- Medium-Priority Missing Skills: {', '.join(gap_report.get('medium_priority_missing', [])) or 'None'}",
            ]
        )

    if roadmap and roadmap.get("items"):
        txt_lines.extend(["", "4. RECOMMENDED LEARNING ROADMAP & PROJECTS"])
        for idx, r_item in enumerate(roadmap["items"][:5], start=1):
            txt_lines.extend(
                [
                    f"{idx}. {r_item.get('skill')} [{r_item.get('priority', 'MEDIUM')}] ({r_item.get('estimated_duration', 'Estimate: 2-3 weeks')})",
                    f"   Why it matters: {r_item.get('why_it_matters', '')}",
                    f"   Suggested Project: {r_item.get('suggested_project', '')}",
                ]
            )

    plain_text = "\n".join(txt_lines)

    # Responsive sharp-edged Navy/Slate HTML template (no emojis, no em dashes, no gradients, no rounded corners)
    rows_html = []
    for item in listings[:10]:
        apply_link = item.apply_url or item.preferred_source or item.source_url
        orig_link = item.preferred_source or item.source_url
        links_html = []
        if apply_link:
            links_html.append(
                f'<a href="{html.escape(apply_link)}" style="display:inline-block;padding:6px 12px;background:#0f2942;color:#ffffff;text-decoration:none;font-size:12px;font-weight:600;margin-right:8px;">Apply Now</a>'
            )
        if orig_link:
            links_html.append(
                f'<a href="{html.escape(orig_link)}" style="display:inline-block;padding:6px 12px;border:1px solid #0f2942;color:#0f2942;text-decoration:none;font-size:12px;font-weight:600;">View Source</a>'
            )
        rows_html.append(
            f"""
            <tr>
              <td style="padding:14px;border:1px solid #cbd5e1;border-left:4px solid #0f2942;background:#ffffff;">
                <table width="100%" cellpadding="0" cellspacing="0" border="0">
                  <tr>
                    <td style="font-size:15px;font-weight:700;color:#0f2942;">{html.escape(item.role_title)}</td>
                    <td align="right" style="font-size:13px;font-weight:700;color:#1e40af;white-space:nowrap;">Match: {item.match_score}/100</td>
                  </tr>
                </table>
                <div style="font-size:13px;color:#334155;margin-top:4px;">
                  {html.escape(item.company)} | {html.escape(item.location)} ({html.escape(item.work_mode)})
                </div>
                <div style="font-size:12px;color:#475569;margin-top:6px;">
                  <strong>Status:</strong> {html.escape(item.verification_status)} &nbsp;|&nbsp;
                  <strong>Eligibility:</strong> {html.escape(item.eligibility_status)} &nbsp;|&nbsp;
                  <strong>Duration:</strong> {html.escape(item.duration)} &nbsp;|&nbsp;
                  <strong>Stipend:</strong> {html.escape(item.stipend)} &nbsp;|&nbsp;
                  <strong>Deadline:</strong> {html.escape(item.deadline)}
                </div>
                <div style="font-size:12px;color:#0f172a;margin-top:6px;">
                  <strong>Matched Skills:</strong> {html.escape(', '.join(item.matched_skills[:6]) or 'None')}<br/>
                  <strong>Missing Skills:</strong> {html.escape(', '.join(item.missing_skills[:6]) or 'None')}
                </div>
                <div style="font-size:12px;color:#334155;margin-top:6px;">
                  {html.escape(item.match_rationale or '')}
                </div>
                <div style="margin-top:10px;">{''.join(links_html)}</div>
              </td>
            </tr>
            <tr><td style="height:10px;"></td></tr>
            """
        )

    if not rows_html:
        rows_html.append(
            '<tr><td style="padding:12px;border:1px solid #cbd5e1;background:#ffffff;color:#334155;">No internship listings discovered yet.</td></tr>'
        )

    gap_html = ""
    if gap_report:
        gap_html = f"""
        <div style="margin-top:18px;padding:14px;border:1px solid #cbd5e1;background:#f8fafc;">
          <div style="font-size:14px;font-weight:700;color:#0f2942;margin-bottom:6px;">Academic &amp; Skill Gap Findings</div>
          <div style="font-size:12px;color:#0f172a;line-height:1.6;">
            <strong>Demonstrated Skills:</strong> {html.escape(', '.join(gap_report.get('possessed_skills', [])) or 'None')}<br/>
            <strong>Needs Proof / Partial:</strong> {html.escape(', '.join(gap_report.get('skills_to_improve', [])) or 'None')}<br/>
            <strong>High-Priority Missing:</strong> {html.escape(', '.join(gap_report.get('high_priority_missing', [])) or 'None')}<br/>
            <strong>Medium-Priority Missing:</strong> {html.escape(', '.join(gap_report.get('medium_priority_missing', [])) or 'None')}
          </div>
        </div>
        """

    roadmap_html = ""
    if roadmap and roadmap.get("items"):
        rd_items = []
        for r_item in roadmap["items"][:5]:
            rd_items.append(
                f"""
                <li style="margin-bottom:8px;">
                  <strong>{html.escape(str(r_item.get('skill', '')))}</strong>
                  [{html.escape(str(r_item.get('priority', 'MEDIUM')))}]
                  ({html.escape(str(r_item.get('estimated_duration', 'Estimate: 2-3 weeks')))})<br/>
                  <span style="color:#334155;">Project: {html.escape(str(r_item.get('suggested_project', '')))}</span>
                </li>
                """
            )
        roadmap_html = f"""
        <div style="margin-top:16px;padding:14px;border:1px solid #cbd5e1;background:#ffffff;">
          <div style="font-size:14px;font-weight:700;color:#0f2942;margin-bottom:6px;">Personalised Learning Roadmap</div>
          <ul style="margin:0;padding-left:18px;font-size:12px;color:#0f172a;line-height:1.5;">
            {''.join(rd_items)}
          </ul>
        </div>
        """

    profile_summary_html = ""
    if profile:
        profile_summary_html = f"""
        <div style="padding:14px;border:1px solid #cbd5e1;background:#f8fafc;margin-bottom:16px;">
          <div style="font-size:14px;font-weight:700;color:#0f2942;margin-bottom:6px;">Research Profile Summary</div>
          <div style="font-size:12px;color:#0f172a;line-height:1.6;">
            <strong>Candidate:</strong> {html.escape(candidate_label)}<br/>
            <strong>Qualification:</strong> {html.escape(profile.degree or 'Not stated')} (Graduation: {html.escape(str(profile.graduation_year or 'Not stated'))})<br/>
            <strong>Skills:</strong> {html.escape(', '.join(profile.skills) or 'None listed')}<br/>
            <strong>Target Roles:</strong> {html.escape(', '.join(profile.preferred_roles) or 'None listed')}<br/>
            <strong>Search Mode:</strong> {html.escape(profile.search_mode)}
          </div>
        </div>
        """

    html_body = f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1.0"></head>
<body style="margin:0;padding:0;background:#f1f5f9;font-family:Arial,Helvetica,sans-serif;">
  <table width="100%" cellpadding="0" cellspacing="0" border="0" style="background:#f1f5f9;padding:20px 10px;">
    <tr>
      <td align="center">
        <table width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width:680px;background:#ffffff;border:1px solid #cbd5e1;">
          <tr>
            <td style="background:#0f2942;padding:18px 20px;color:#ffffff;">
              <div style="font-size:18px;font-weight:700;">TinyFish Internship Finder</div>
              <div style="font-size:12px;color:#cbd5e1;margin-top:4px;">Live Discovery, Eligibility Verification, and Skill Roadmap Report</div>
            </td>
          </tr>
          <tr>
            <td style="padding:20px;">
              {profile_summary_html}
              <div style="font-size:15px;font-weight:700;color:#0f2942;margin-bottom:10px;">
                Discovered Internships &amp; Recommendations ({len(listings)} total)
              </div>
              <table width="100%" cellpadding="0" cellspacing="0" border="0">
                {''.join(rows_html)}
              </table>
              {gap_html}
              {roadmap_html}
            </td>
          </tr>
          <tr>
            <td style="padding:14px 20px;background:#f8fafc;border-top:1px solid #cbd5e1;font-size:11px;color:#475569;">
              Generated by TinyFish Internship Finder at {html.escape(utc_now_iso())}. Sent only upon explicit user consent.
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""

    return subject, plain_text, html_body


def compute_email_fingerprint(
    recipient_email: str,
    listings: List[InternshipListing],
    profile: Optional[StudentProfile] = None,
) -> str:
    """Compute a deterministic digest for duplicate-send prevention."""
    ids = "|".join(f"{x.id}:{x.match_score}:{x.verification_status}" for x in listings[:10])
    pid = profile.id if profile else "none"
    seed = f"{recipient_email.strip().lower()}|{pid}|{ids}"
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:20]


class EmailService:
    """Server-side email sender using configured SMTP, Resend, or SendGrid credentials."""

    def __init__(self, *, config: Optional[AppConfig] = None, db: Optional[DatabaseManager] = None) -> None:
        self.config = config or get_config()
        self.db = db
        self._sent_fingerprints: set[str] = set()

    @property
    def is_configured(self) -> bool:
        return self.config.has_email_config

    def _has_recent_duplicate(self, fingerprint: str) -> bool:
        if fingerprint in self._sent_fingerprints:
            return True
        if self.db:
            try:
                logs = self.db.list_api_logs(limit=40)
                for row in logs:
                    if row.get("operation") == "send_results_email" and row.get("status") == "success":
                        if fingerprint in (row.get("details_json") or ""):
                            return True
            except Exception:
                pass
        return False

    def _log_db(
        self,
        *,
        status: str,
        duration_ms: int,
        error_message: str = "",
        provider: str = "",
        fingerprint: str = "",
    ) -> None:
        if not self.db:
            return
        try:
            self.db.log_api_execution(
                service=f"email:{provider or self.config.email_provider}",
                operation="send_results_email",
                status=status,
                duration_ms=duration_ms,
                error_message=error_message,
                details={"fingerprint": fingerprint} if fingerprint else None,
            )
        except Exception:
            pass

    def _send_via_smtp(self, recipient: str, subject: str, plain_text: str, html_body: str) -> None:
        msg = EmailMessage()
        sender = self.config.email_from or self.config.smtp_user
        msg["Subject"] = subject
        msg["From"] = sender
        msg["To"] = recipient
        msg.set_content(plain_text)
        msg.add_alternative(html_body, subtype="html")

        host = self.config.smtp_host
        port = int(self.config.smtp_port)
        context = ssl.create_default_context()

        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=25, context=context) as server:
                server.login(self.config.smtp_user, self.config.smtp_password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=25) as server:
                if self.config.smtp_use_tls:
                    server.starttls(context=context)
                server.login(self.config.smtp_user, self.config.smtp_password)
                server.send_message(msg)

    def _send_via_resend(self, recipient: str, subject: str, plain_text: str, html_body: str) -> None:
        resp = requests.post(
            "https://api.resend.com/emails",
            headers={
                "Authorization": f"Bearer {self.config.email_api_key}",
                "Content-Type": "application/json",
            },
            json={
                "from": self.config.email_from,
                "to": [recipient],
                "subject": subject,
                "text": plain_text,
                "html": html_body,
            },
            timeout=25,
        )
        if not resp.ok:
            raise RuntimeError(f"Resend API returned HTTP {resp.status_code}: {resp.text[:250]}")

    def _send_via_sendgrid(self, recipient: str, subject: str, plain_text: str, html_body: str) -> None:
        resp = requests.post(
            "https://api.sendgrid.com/v3/mail/send",
            headers={
                "Authorization": f"Bearer {self.config.email_api_key}",
                "Content-Type": "application/json",
            },
            json={
                "personalizations": [{"to": [{"email": recipient}]}],
                "from": {"email": self.config.email_from},
                "subject": subject,
                "content": [
                    {"type": "text/plain", "value": plain_text},
                    {"type": "text/html", "value": html_body},
                ],
            },
            timeout=25,
        )
        if not resp.ok:
            raise RuntimeError(f"SendGrid API returned HTTP {resp.status_code}: {resp.text[:250]}")

    def send_results_email(
        self,
        *,
        recipient_email: str,
        consent_given: bool,
        profile: Optional[StudentProfile],
        listings: List[InternshipListing],
        gap_report: Optional[Dict[str, Any]] = None,
        roadmap: Optional[Dict[str, Any]] = None,
        allow_duplicate: bool = False,
    ) -> EmailDeliveryResult:
        """Validate email and consent, then send actual TinyFish results via configured server-side provider."""
        if not consent_given:
            return EmailDeliveryResult(
                ok=False,
                recipient=recipient_email,
                provider=self.config.email_provider,
                error_message="Explicit user consent is required before sending results via email.",
            )

        ok_email, email_err = is_valid_recipient_email(recipient_email)
        if not ok_email:
            return EmailDeliveryResult(
                ok=False,
                recipient=recipient_email,
                provider=self.config.email_provider,
                error_message=email_err,
            )

        if not self.is_configured:
            msg = self.config.email_config_guidance()
            self._log_db(status="failed", duration_ms=0, error_message=msg)
            return EmailDeliveryResult(
                ok=False,
                recipient=recipient_email.strip(),
                provider=self.config.email_provider,
                error_message=msg,
            )

        recipient = recipient_email.strip()
        fingerprint = compute_email_fingerprint(recipient, listings, profile)
        if not allow_duplicate and self._has_recent_duplicate(fingerprint):
            return EmailDeliveryResult(
                ok=False,
                recipient=recipient,
                provider=self.config.email_provider,
                error_message="These exact results were already sent to this email address. Enable resend confirmation to send again.",
            )

        subject, plain_text, html_body = build_results_email_content(
            profile=profile,
            listings=listings,
            gap_report=gap_report,
            roadmap=roadmap,
        )

        start = time.perf_counter()
        try:
            if self.config.email_provider == "resend":
                self._send_via_resend(recipient, subject, plain_text, html_body)
            elif self.config.email_provider == "sendgrid":
                self._send_via_sendgrid(recipient, subject, plain_text, html_body)
            else:
                self._send_via_smtp(recipient, subject, plain_text, html_body)

            elapsed_ms = int((time.perf_counter() - start) * 1000)
            self._sent_fingerprints.add(fingerprint)
            self._log_db(status="success", duration_ms=elapsed_ms, fingerprint=fingerprint)
            return EmailDeliveryResult(
                ok=True,
                recipient=recipient,
                provider=self.config.email_provider,
                message=f"Results email delivered to {recipient} via {self.config.email_provider}.",
                duration_ms=elapsed_ms,
            )
        except Exception as exc:
            elapsed_ms = int((time.perf_counter() - start) * 1000)
            safe_err = redact_secrets(f"Email delivery failed: {exc}")
            self._log_db(status="failed", duration_ms=elapsed_ms, error_message=safe_err)
            return EmailDeliveryResult(
                ok=False,
                recipient=recipient,
                provider=self.config.email_provider,
                error_message=safe_err,
                duration_ms=elapsed_ms,
            )
