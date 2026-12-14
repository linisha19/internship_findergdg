"""Configurable LLM client supporting Google Gemini and OpenAI-compatible APIs."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Type, TypeVar

from pydantic import BaseModel, Field, ValidationError

from config import AppConfig, _clean_secret_value, get_config
from database.db import DatabaseManager
from utils.logger import get_logger, redact_secrets
from utils.security import wrap_untrusted_content

logger = get_logger(__name__)

ModelT = TypeVar("ModelT", bound=BaseModel)


# ---------------------------------------------------------------------------
# Structured JSON Output Schemas
# ---------------------------------------------------------------------------
class ResumeProjectItemSchema(BaseModel):
    title: str = ""
    details: str = ""


class ResumeExperienceItemSchema(BaseModel):
    role: str = ""
    details: str = ""


class ExtractedResumeSchema(BaseModel):
    education: List[str] = Field(default_factory=list)
    graduation_year: Optional[int] = None
    technical_skills: List[str] = Field(default_factory=list)
    programming_languages: List[str] = Field(default_factory=list)
    frameworks: List[str] = Field(default_factory=list)
    tools: List[str] = Field(default_factory=list)
    certifications: List[str] = Field(default_factory=list)
    projects: List[ResumeProjectItemSchema] = Field(default_factory=list)
    work_experience: List[ResumeExperienceItemSchema] = Field(default_factory=list)
    internship_experience: List[ResumeExperienceItemSchema] = Field(default_factory=list)
    achievements: List[str] = Field(default_factory=list)


class ClassifiedSkillItemSchema(BaseModel):
    skill: str
    category: str = "Technical Skill"
    evidence_status: str = "listed_without_evidence"
    supporting_evidence: List[str] = Field(default_factory=list)
    confidence: float = 0.7


class ClassifiedSkillsResponseSchema(BaseModel):
    classified_skills: List[ClassifiedSkillItemSchema] = Field(default_factory=list)


class JobDescriptionAnalysisSchema(BaseModel):
    is_internship: bool = True
    employment_type: str = "Internship"
    skills_required: List[str] = Field(default_factory=list)
    preferred_skills: List[str] = Field(default_factory=list)
    degree_requirements: List[str] = Field(default_factory=list)
    graduation_year_requirements: List[str] = Field(default_factory=list)
    domain_tags: List[str] = Field(default_factory=list)
    responsibilities: List[str] = Field(default_factory=list)
    eligibility_summary: str = "Not stated"


class MatchExplanationSchema(BaseModel):
    semantic_matched_skills: List[str] = Field(default_factory=list)
    partially_matched_skills: List[str] = Field(default_factory=list)
    match_rationale: str = ""
    eligibility_reasoning: str = ""


class RoadmapItemSchema(BaseModel):
    skill: str
    priority: str = "MEDIUM"
    why_it_matters: str = ""
    relevant_internships: List[str] = Field(default_factory=list)
    current_evidence: str = "Not found"
    learning_resources: List[str] = Field(default_factory=list)
    practical_exercises: List[str] = Field(default_factory=list)
    suggested_project: str = ""
    estimated_duration: str = "Estimate: 2-3 weeks"


class LearningRoadmapSchema(BaseModel):
    items: List[RoadmapItemSchema] = Field(default_factory=list)
    summary: str = ""


@dataclass
class LLMCallResult:
    ok: bool
    data: Any = None
    used_fallback: bool = False
    error_message: str = ""
    duration_ms: int = 0
    provider: str = ""
    model: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)


class LLMClient:
    """Provider-agnostic LLM client with structured JSON validation and retry handling."""

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        provider: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: int = 2,
        config: Optional[AppConfig] = None,
        db: Optional[DatabaseManager] = None,
    ) -> None:
        self.config = config or get_config()
        self.api_key = _clean_secret_value(api_key if api_key is not None else self.config.llm_api_key)
        self.model = (model if model is not None else self.config.llm_model).strip() or "gemini-3.8-flash"
        self.base_url = (base_url if base_url is not None else self.config.llm_base_url).strip()
        self.provider = self._resolve_provider(provider or self.config.llm_provider, self.model, self.base_url)
        self.timeout = float(timeout if timeout is not None else self.config.llm_timeout_seconds)
        self.max_retries = max(0, int(max_retries))
        self.db = db
        self.last_error: str = ""
        self.last_used_fallback: bool = not self.is_configured

    @staticmethod
    def _resolve_provider(provider: str, model: str, base_url: str) -> str:
        p = (provider or "").strip().lower()
        if p in {"gemini", "google"} and not base_url:
            return "gemini"
        if p in {"openai", "openai_compatible", "openrouter", "groq"} or base_url:
            return "openai"
        if model.lower().startswith(("gpt-", "o1", "o3", "o4", "claude-", "llama", "deepseek")):
            return "openai"
        return "gemini"

    @property
    def is_configured(self) -> bool:
        # Local OpenAI-compatible servers (e.g. Ollama) might use a dummy key if base_url is set.
        return bool(self.api_key) or (self.provider == "openai" and bool(self.base_url))

    def _log_db(self, *, operation: str, status: str, duration_ms: int, error_message: str = "") -> None:
        if not self.db:
            return
        try:
            self.db.log_api_execution(
                service=f"llm:{self.provider}",
                operation=operation,
                status=status,
                duration_ms=duration_ms,
                error_message=error_message,
                details={"model": self.model},
            )
        except Exception:
            pass

    @staticmethod
    def _extract_json_payload(raw_text: str) -> Dict[str, Any]:
        if not raw_text or not raw_text.strip():
            raise ValueError("LLM returned an empty response.")
        text = raw_text.strip()
        fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE)
        if fence:
            text = fence.group(1).strip()
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            text = text[start : end + 1]
        parsed = json.loads(text)
        if not isinstance(parsed, dict):
            raise ValueError("LLM JSON root must be an object.")
        return parsed

    def _call_gemini(self, *, system_prompt: str, user_prompt: str, schema: Type[ModelT]) -> str:
        from google import genai
        from google.genai import types

        timeout_ms = max(1000, int(self.timeout * 1000))
        client = genai.Client(
            api_key=self.api_key,
            http_options=types.HttpOptions(timeout=timeout_ms),
        )
        config = types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=0.1,
            response_mime_type="application/json",
            response_json_schema=schema.model_json_schema(),
        )
        response = client.models.generate_content(
            model=self.model,
            contents=user_prompt,
            config=config,
        )
        text = getattr(response, "text", None)
        if not text and getattr(response, "candidates", None):
            parts = response.candidates[0].content.parts
            text = "".join(getattr(p, "text", "") for p in parts if getattr(p, "text", None))
        return text or ""

    @staticmethod
    def _is_non_retryable_api_error(exc: Exception) -> bool:
        code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
        if isinstance(code, int) and code in (400, 401, 403, 404):
            return True
        msg = str(exc).lower()
        return any(
            marker in msg
            for marker in (
                "api_key_invalid",
                "api key not valid",
                "invalid api key",
                "unauthorized",
                "permission_denied",
                "permission denied",
                "model not found",
                "is not found for api version",
            )
        )

    def _call_openai_compatible(self, *, system_prompt: str, user_prompt: str, schema: Type[ModelT]) -> str:
        from openai import OpenAI

        kwargs: Dict[str, Any] = {
            "api_key": self.api_key or "local-key",
            "timeout": self.timeout,
        }
        if self.base_url:
            kwargs["base_url"] = self.base_url

        client = OpenAI(**kwargs)
        schema_json = json.dumps(schema.model_json_schema(), indent=2)
        augmented_system = (
            f"{system_prompt}\n\n"
            "Return ONLY valid JSON matching this JSON schema:\n"
            f"{schema_json}"
        )
        completion = client.chat.completions.create(
            model=self.model,
            temperature=0.1,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": augmented_system},
                {"role": "user", "content": user_prompt},
            ],
        )
        return completion.choices[0].message.content or ""

    def generate_structured(
        self,
        *,
        operation: str,
        system_prompt: str,
        user_prompt: str,
        schema: Type[ModelT],
        max_input_chars: int = 18000,
    ) -> LLMCallResult:
        """Invoke the configured LLM, enforce JSON schema validation, and retry transient failures."""
        if not self.is_configured:
            msg = self.config.llm_config_guidance()
            self.last_error = msg
            self.last_used_fallback = True
            return LLMCallResult(
                ok=False,
                used_fallback=True,
                error_message=msg,
                provider=self.provider,
                model=self.model,
            )

        trimmed_prompt = user_prompt[:max_input_chars]
        attempts = self.max_retries + 1
        start = time.perf_counter()
        last_err = ""

        for attempt in range(attempts):
            retryable = True
            try:
                if self.provider == "gemini":
                    raw = self._call_gemini(system_prompt=system_prompt, user_prompt=trimmed_prompt, schema=schema)
                else:
                    raw = self._call_openai_compatible(
                        system_prompt=system_prompt, user_prompt=trimmed_prompt, schema=schema
                    )
                payload = self._extract_json_payload(raw)
                validated = schema.model_validate(payload)
                elapsed_ms = int((time.perf_counter() - start) * 1000)
                self.last_error = ""
                self.last_used_fallback = False
                self._log_db(operation=operation, status="success", duration_ms=elapsed_ms)
                return LLMCallResult(
                    ok=True,
                    data=validated,
                    used_fallback=False,
                    duration_ms=elapsed_ms,
                    provider=self.provider,
                    model=self.model,
                )
            except (json.JSONDecodeError, ValidationError, ValueError) as exc:
                last_err = redact_secrets(f"Structured output validation failed: {exc}")
            except Exception as exc:
                last_err = redact_secrets(f"LLM API error: {exc}")
                if self._is_non_retryable_api_error(exc):
                    retryable = False

            if retryable and attempt < attempts - 1:
                time.sleep(min(6.0, 0.8 * (2**attempt)))
            elif not retryable:
                break

        elapsed_ms = int((time.perf_counter() - start) * 1000)
        self.last_error = last_err
        self.last_used_fallback = True
        self._log_db(operation=operation, status="failed", duration_ms=elapsed_ms, error_message=last_err)
        return LLMCallResult(
            ok=False,
            used_fallback=True,
            error_message=last_err,
            duration_ms=elapsed_ms,
            provider=self.provider,
            model=self.model,
        )

    def test_connection(self) -> LLMCallResult:
        """Perform a minimal structured API test against the configured LLM provider."""
        class _PingSchema(BaseModel):
            status: str = "ok"

        return self.generate_structured(
            operation="test_connection",
            system_prompt="Respond strictly with JSON {\"status\": \"ok\"}.",
            user_prompt="Ping",
            schema=_PingSchema,
            max_input_chars=200,
        )

    # ------------------------------------------------------------------
    # Domain-Specific AI Methods
    # ------------------------------------------------------------------
    def extract_resume_structured(self, resume_text: str) -> LLMCallResult:
        system = (
            "You are an expert technical career analyst. Extract factual structured information from the student's "
            "resume text. Never invent degrees, graduation years, projects, or skills not present in the resume."
        )
        prompt = f"Extract education, skills, projects, experience, and achievements from:\n\n{resume_text}"
        return self.generate_structured(
            operation="extract_resume",
            system_prompt=system,
            user_prompt=prompt,
            schema=ExtractedResumeSchema,
        )

    def classify_resume_skills(self, resume_text: str, candidate_skills: List[str]) -> LLMCallResult:
        system = (
            "Classify each candidate skill strictly using evidence in the resume:\n"
            "- 'demonstrated': backed by concrete projects, internships, or work experience\n"
            "- 'partially_demonstrated': mentioned in coursework or brief context without full project depth\n"
            "- 'listed_without_evidence': listed in a skills section only, with no project/experience proof\n"
            "- 'not_found': not evidenced in the resume.\n"
            "Cite exact project/experience phrases from the resume as supporting_evidence."
        )
        prompt = (
            f"Candidate skills to evaluate: {', '.join(candidate_skills)}\n\n"
            f"Resume text:\n{resume_text}"
        )
        return self.generate_structured(
            operation="classify_skills",
            system_prompt=system,
            user_prompt=prompt,
            schema=ClassifiedSkillsResponseSchema,
        )

    def analyze_job_description(self, *, role_title: str, company: str, raw_text: str) -> LLMCallResult:
        system = (
            "Analyze the scraped job posting below. Extract only facts explicitly stated in the text. "
            "Never invent deadlines, stipends, or eligibility rules. Preserve exact wording for eligibility constraints. "
            "Set is_internship=false if the role is clearly a full-time experienced job rather than an internship/trainee/co-op."
        )
        safe_block = wrap_untrusted_content(f"{company} - {role_title}", raw_text, max_chars=12000)
        prompt = f"Role Title: {role_title}\nCompany: {company}\n\n{safe_block}"
        return self.generate_structured(
            operation="analyze_job_description",
            system_prompt=system,
            user_prompt=prompt,
            schema=JobDescriptionAnalysisSchema,
        )

    def explain_match(self, *, student_summary: str, internship_summary: str) -> LLMCallResult:
        system = (
            "Provide concise semantic matching and eligibility reasoning between the student profile and the internship. "
            "Do not invent job requirements or student skills."
        )
        prompt = f"STUDENT PROFILE:\n{student_summary}\n\nINTERNSHIP:\n{internship_summary}"
        return self.generate_structured(
            operation="explain_match",
            system_prompt=system,
            user_prompt=prompt,
            schema=MatchExplanationSchema,
            max_input_chars=10000,
        )

    def generate_learning_roadmap(
        self,
        *,
        student_summary: str,
        target_domain: str,
        prioritised_gaps: List[Dict[str, Any]],
    ) -> LLMCallResult:
        system = (
            "You are a technical mentor creating a personalised, hands-on learning roadmap for a student.\n"
            "For each missing skill provided, explain why it matters for the target internships, recommend concrete "
            "learning resources, practical exercises, a resume-worthy portfolio project, and an estimated learning "
            "duration clearly prefixed with 'Estimate:'. Avoid generic fluff."
        )
        gaps_json = json.dumps(prioritised_gaps[:10], indent=2)
        prompt = (
            f"Target Domain: {target_domain}\n"
            f"Student Background:\n{student_summary}\n\n"
            f"Prioritised Missing / Weak Skills:\n{gaps_json}"
        )
        return self.generate_structured(
            operation="generate_learning_roadmap",
            system_prompt=system,
            user_prompt=prompt,
            schema=LearningRoadmapSchema,
            max_input_chars=12000,
        )
