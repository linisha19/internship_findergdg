"""Application configuration loaded securely from environment variables or Streamlit secrets."""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env", override=False)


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


@dataclass
class AppConfig:
    """Runtime configuration for TinyFish Internship Finder."""

    tinyfish_api_key: str = field(default_factory=lambda: get_secret_or_env("TINYFISH_API_KEY", ""))
    tinyfish_base_url: str = field(
        default_factory=lambda: get_secret_or_env("TINYFISH_BASE_URL", "https://agent.tinyfish.ai")
        or "https://agent.tinyfish.ai"
    )
    llm_provider: str = field(
        default_factory=lambda: get_secret_or_env("LLM_PROVIDER", "gemini").lower() or "gemini"
    )
    llm_api_key: str = field(default_factory=lambda: get_secret_or_env("LLM_API_KEY", ""))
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
    max_resume_bytes: int = 10 * 1024 * 1024  # 10 MB upload cap
    max_search_queries: int = 6
    max_agent_visits_per_search: int = 12
    verification_ttl_minutes: int = 60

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


def get_config() -> AppConfig:
    """Return a fresh AppConfig instance reading current environment and Streamlit secrets."""
    return AppConfig()
