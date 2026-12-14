"""Application configuration loaded securely from environment variables or Streamlit secrets."""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env", override=False)

_PLACEHOLDER_VALUES = frozenset(
    {
        "your_tinyfish_api_key_here",
        "your_actual_tinyfish_api_key",
        "your_llm_api_key_here",
        "your_actual_llm_api_key",
        "your_api_key_here",
        "changeme",
        "replace_me",
    }
)


def _clean_secret_value(raw: str) -> str:
    val = (raw or "").strip()
    if not val or val.lower() in _PLACEHOLDER_VALUES:
        return ""
    return val


SUPPORTED_DOMAINS = [
    "Artificial Intelligence",
    "Machine Learning",
    "Cybersecurity",
    "OSINT",
    "Software Development",
    "Data Science",
    "Fintech",
    "Cloud Computing",
    "Web Development",
    "Research",
    "Product Management",
    "Other",
]

DEFAULT_SCORING_WEIGHTS: Dict[str, int] = {
    "technical_skills": 30,
    "role_relevance": 20,
    "educational_eligibility": 15,
    "experience_projects": 10,
    "domain_preference": 10,
    "location_work_mode": 5,
    "duration_preference": 5,
    "stipend_preference": 5,
}

APPLICATION_STATUSES = [
    "Interested",
    "To Apply",
    "Applied",
    "Assessment",
    "Interview",
    "Rejected",
    "Offer Received",
]

SEARCH_MODES = {
    "discover": "Discover For Me",
    "target": "My Target Companies",
    "hybrid": "Hybrid (Recommended)",
}


def get_secret_or_env(name: str, default: str = "") -> str:
    """Read a setting from os.environ first, falling back safely to st.secrets."""
    env_val = os.getenv(name)
    if env_val is not None and env_val.strip():
        return env_val.strip()

    try:
        import streamlit as st

        if hasattr(st, "secrets"):
            val = st.secrets.get(name, None)
            if val is not None and str(val).strip():
                return str(val).strip()
    except Exception:
        # Missing secrets.toml, non-Streamlit context, or runtime outside Streamlit
        pass

    return default


def _env_int(name: str, default: int) -> int:
    raw = get_secret_or_env(name, "")
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = get_secret_or_env(name, "")
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def is_cloud_runtime() -> bool:
    """Detect whether the app appears to run inside Streamlit Community Cloud or a container mount."""
    return (
        Path("/mount/src").exists()
        or bool(os.getenv("STREAMLIT_SHARING_MODE"))
        or bool(os.getenv("IS_STREAMLIT_CLOUD"))
    )


def _resolve_db_path(raw: str) -> Path:
    p = Path((raw or "").strip() or "data/internship_finder.db")
    if not p.is_absolute():
        p = BASE_DIR / p
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        probe = p.parent / ".write_probe"
        probe.touch(exist_ok=True)
        probe.unlink(missing_ok=True)
        return p
    except OSError:
        fallback = Path(tempfile.gettempdir()) / "internship_finder" / p.name
        fallback.parent.mkdir(parents=True, exist_ok=True)
        return fallback


def _resolve_llm_api_key(provider: str) -> str:
    primary = _clean_secret_value(get_secret_or_env("LLM_API_KEY", ""))
    if primary:
        return primary
    prov = (provider or "gemini").strip().lower()
    if prov in {"gemini", "google"}:
        for alt in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
            val = _clean_secret_value(get_secret_or_env(alt, ""))
            if val:
                return val
    elif prov in {"openai", "openai_compatible"}:
        val = _clean_secret_value(get_secret_or_env("OPENAI_API_KEY", ""))
        if val:
            return val
    return ""


@dataclass
class AppConfig:
    """Runtime configuration for TinyFish Internship Finder."""

    tinyfish_api_key: str = field(default_factory=lambda: _clean_secret_value(get_secret_or_env("TINYFISH_API_KEY", "")))
    tinyfish_base_url: str = field(
        default_factory=lambda: get_secret_or_env("TINYFISH_BASE_URL", "https://agent.tinyfish.ai")
        or "https://agent.tinyfish.ai"
    )
    llm_provider: str = field(
        default_factory=lambda: get_secret_or_env("LLM_PROVIDER", "gemini").lower() or "gemini"
    )
    llm_api_key: str = field(default="")
    llm_model: str = field(
        default_factory=lambda: get_secret_or_env("LLM_MODEL", "gemini-3.8-flash") or "gemini-3.8-flash"
    )
    llm_base_url: str = field(default_factory=lambda: get_secret_or_env("LLM_BASE_URL", ""))

    app_env: str = field(default_factory=lambda: get_secret_or_env("APP_ENV", "development"))
    log_level: str = field(default_factory=lambda: get_secret_or_env("LOG_LEVEL", "INFO").upper())
    database_path: Path = field(
        default_factory=lambda: _resolve_db_path(get_secret_or_env("DATABASE_PATH", "data/internship_finder.db"))
    )
    max_concurrent_agents: int = field(default_factory=lambda: max(1, min(8, _env_int("MAX_CONCURRENT_AGENTS", 3))))
    tinyfish_timeout_seconds: float = field(
        default_factory=lambda: max(15.0, _env_float("TINYFISH_TIMEOUT_SECONDS", 120.0))
    )
    llm_timeout_seconds: float = field(default_factory=lambda: max(10.0, _env_float("LLM_TIMEOUT_SECONDS", 45.0)))

    # Email Delivery Configuration (Server-Side Only)
    email_provider: str = field(
        default_factory=lambda: get_secret_or_env("EMAIL_PROVIDER", "smtp").lower() or "smtp"
    )
    email_api_key: str = field(default_factory=lambda: get_secret_or_env("EMAIL_API_KEY", ""))
    email_from: str = field(default_factory=lambda: get_secret_or_env("EMAIL_FROM", ""))
    smtp_host: str = field(default_factory=lambda: get_secret_or_env("SMTP_HOST", ""))
    smtp_port: int = field(default_factory=lambda: _env_int("SMTP_PORT", 587))
    smtp_user: str = field(default_factory=lambda: get_secret_or_env("SMTP_USER", ""))
    smtp_password: str = field(default_factory=lambda: get_secret_or_env("SMTP_PASSWORD", ""))
    smtp_use_tls: bool = field(
        default_factory=lambda: get_secret_or_env("SMTP_USE_TLS", "true").lower() in {"1", "true", "yes"}
    )

    max_resume_bytes: int = 10 * 1024 * 1024  # 10 MB upload cap
    max_search_queries: int = 6
    max_agent_visits_per_search: int = 12
    verification_ttl_minutes: int = 60

    def __post_init__(self) -> None:
        if not self.llm_api_key:
            self.llm_api_key = _resolve_llm_api_key(self.llm_provider)

    def reload(self) -> "AppConfig":
        """Reload environment variables from .env."""
        load_dotenv(BASE_DIR / ".env", override=True)
        return AppConfig()

    @property
    def has_tinyfish_key(self) -> bool:
        return bool(self.tinyfish_api_key)

    @property
    def has_llm_key(self) -> bool:
        return bool(self.llm_api_key)

    @property
    def has_email_config(self) -> bool:
        if self.email_provider in ("resend", "sendgrid"):
            return bool(self.email_api_key and self.email_from)
        return bool(self.smtp_host and self.smtp_user and self.smtp_password)

    def missing_email_config_fields(self) -> List[str]:
        """Return the exact environment variable names still missing for the configured email provider."""
        if self.email_provider in ("resend", "sendgrid"):
            missing = []
            if not self.email_api_key:
                missing.append("EMAIL_API_KEY")
            if not self.email_from:
                missing.append("EMAIL_FROM")
            return missing
        missing = []
        if not self.smtp_host:
            missing.append("SMTP_HOST")
        if not self.smtp_user:
            missing.append("SMTP_USER")
        if not self.smtp_password:
            missing.append("SMTP_PASSWORD")
        return missing

    def email_config_guidance(self) -> str:
        """Return a clear, user-facing explanation of which email credentials are missing."""
        missing = self.missing_email_config_fields()
        if not missing:
            return f"Email service is configured ({self.email_provider})."
        if self.email_provider in ("resend", "sendgrid"):
            return (
                f"Email is not configured for provider '{self.email_provider}'. "
                f"Missing: {', '.join(missing)}. Set them in .env or Streamlit Secrets."
            )
        return (
            f"Email is not configured for SMTP. Missing: {', '.join(missing)}. "
            "Set them in .env or Streamlit Secrets (or switch EMAIL_PROVIDER=resend/sendgrid with EMAIL_API_KEY and EMAIL_FROM)."
        )

    def llm_config_guidance(self) -> str:
        """Return a clear explanation of LLM credential status without exposing secrets."""
        if self.has_llm_key:
            return f"Configured ({self.llm_provider}, model: {self.llm_model})."
        if self.llm_provider in ("gemini", "google"):
            return (
                "Gemini API key is missing (LLM_API_KEY / GEMINI_API_KEY not set). "
                "Running in deterministic fallback mode. Set LLM_API_KEY (or GEMINI_API_KEY) and LLM_MODEL in .env or Streamlit Secrets."
            )
        return (
            f"LLM_API_KEY is missing for provider '{self.llm_provider}'. "
            "Running in deterministic fallback mode."
        )


def get_config() -> AppConfig:
    """Return a fresh AppConfig instance reading current environment and Streamlit secrets."""
    return AppConfig()
