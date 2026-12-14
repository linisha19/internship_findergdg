"""Production TinyFish API client wrapping TinySearch, TinyAgent, Runs, Fetch, and Wallet."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from tinyfish import (
    AgentConfig,
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    BrowserProfile,
    CaptureConfig,
    CompleteEvent,
    InternalServerError,
    NotFoundError,
    PaymentRequiredError,
    PermissionDeniedError,
    ProgressEvent,
    ProxyConfig,
    RateLimitError,
    RequestTimeoutError,
    Run,
    RunStatus,
    SDKError,
    StartedEvent,
    StreamingUrlEvent,
    TinyFish,
)

from config import AppConfig, get_config
from database.db import DatabaseManager
from utils.logger import get_logger, redact_secrets

logger = get_logger(__name__)

_DEFAULT_AGENT_BASE = "https://agent.tinyfish.ai"


@dataclass
class TinyFishCallResult:
    """Normalized result envelope returned by TinyFishClient operations."""

    ok: bool
    data: Any = None
    error_message: str = ""
    error_code: str = ""
    http_status: Optional[int] = None
    duration_ms: int = 0
    retryable: bool = False
    run_id: str = ""
    steps_taken: int = 0
    streaming_url: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)


class TinyFishClient:
    """Reusable TinyFish API client for TinySearch and TinyAgent automation."""

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: int = 2,
        config: Optional[AppConfig] = None,
        db: Optional[DatabaseManager] = None,
        sdk_client: Optional[TinyFish] = None,
    ) -> None:
        self.config = config or get_config()
        self.api_key = (api_key if api_key is not None else self.config.tinyfish_api_key).strip()
        raw_base = (base_url if base_url is not None else self.config.tinyfish_base_url).strip()
        # Preserve TinyFish SDK product routing (api.search.tinyfish.ai / api.fetch.tinyfish.ai)
        # when using the canonical default agent host.
        self._sdk_base_url: Optional[str] = (
            None if (not raw_base or raw_base.rstrip("/") == _DEFAULT_AGENT_BASE) else raw_base.rstrip("/")
        )
        self.display_base_url = raw_base or _DEFAULT_AGENT_BASE
        self.timeout = float(timeout if timeout is not None else self.config.tinyfish_timeout_seconds)
        self.max_retries = max(0, int(max_retries))
        self.db = db
        self._sdk_client = sdk_client

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key)

    def _get_client(self) -> TinyFish:
        if self._sdk_client is not None:
            return self._sdk_client
        if not self.api_key:
            raise ValueError("TINYFISH_API_KEY is not configured. Set it in your .env file.")
        self._sdk_client = TinyFish(
            api_key=self.api_key,
            base_url=self._sdk_base_url,
            timeout=self.timeout,
            max_retries=self.max_retries,
        )
        return self._sdk_client

    def _log_db(
        self,
        *,
        operation: str,
        status: str,
        duration_ms: int,
        http_status: Optional[int] = None,
        error_message: str = "",
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        if not self.db:
            return
        try:
            self.db.log_api_execution(
                service="tinyfish",
                operation=operation,
                status=status,
                duration_ms=duration_ms,
                http_status=http_status,
                error_message=error_message,
                details=details,
            )
        except Exception as exc:
            logger.warning("Failed to persist TinyFish API log: %s", redact_secrets(str(exc)))

    @staticmethod
    def _is_daily_allowance_exhausted(err: RateLimitError) -> bool:
        if err.response is None:
            return False
        try:
            body = err.response.json()
            details = (body.get("error") or {}).get("details") or {}
            return isinstance(details, dict) and details.get("reason") == "free_allowance_exhausted"
        except Exception:
            return False

    @staticmethod
    def _extract_retry_after(err: APIStatusError) -> float:
        if err.response is None:
            return 2.0
        raw = err.response.headers.get("Retry-After")
        if not raw:
            return 2.0
        try:
            return max(0.5, min(30.0, float(raw)))
        except ValueError:
            return 2.0

    def _classify_exception(self, exc: Exception) -> tuple[str, str, Optional[int], bool]:
        """Return (safe_message, error_code, http_status, retryable)."""
        if isinstance(exc, ValueError):
            return redact_secrets(str(exc)), "MISSING_CONFIG", None, False
        if isinstance(exc, AuthenticationError):
            return "TinyFish API authentication failed. Please check TINYFISH_API_KEY.", "AUTH_ERROR", 401, False
        if isinstance(exc, PaymentRequiredError):
            return (
                "TinyFish API allowance exhausted or payment required on your TinyFish account.",
                "PAYMENT_REQUIRED",
                402,
                False,
            )
        if isinstance(exc, PermissionDeniedError):
            return redact_secrets(f"TinyFish permission denied: {exc.message}"), "PERMISSION_DENIED", 403, False
        if isinstance(exc, BadRequestError):
            return redact_secrets(f"Invalid TinyFish request: {exc.message}"), exc.code or "BAD_REQUEST", 400, False
        if isinstance(exc, NotFoundError):
            return redact_secrets(f"TinyFish resource not found: {exc.message}"), "NOT_FOUND", 404, False
        if isinstance(exc, RateLimitError):
            if self._is_daily_allowance_exhausted(exc):
                return (
                    "TinyFish daily free allowance exhausted. Resets at 00:00 UTC or enable wallet billing.",
                    "FREE_ALLOWANCE_EXHAUSTED",
                    429,
                    False,
                )
            return "TinyFish rate limit reached. Please slow down requests.", "RATE_LIMIT", 429, True
        if isinstance(exc, (RequestTimeoutError, APITimeoutError)):
            return "TinyFish request timed out.", "TIMEOUT", 408, True
        if isinstance(exc, APIConnectionError):
            return "Unable to reach TinyFish API servers. Check network connectivity.", "CONNECTION_ERROR", None, True
        if isinstance(exc, InternalServerError):
            return (
                redact_secrets(f"TinyFish server error ({exc.status_code}): {exc.message}"),
                "SERVER_ERROR",
                exc.status_code,
                True,
            )
        if isinstance(exc, APIStatusError):
            return (
                redact_secrets(f"TinyFish API error ({exc.status_code}): {exc.message}"),
                exc.code or "API_STATUS_ERROR",
                exc.status_code,
                exc.status_code >= 500,
            )
        if isinstance(exc, SDKError):
            return redact_secrets(f"TinyFish SDK error: {exc}"), "SDK_ERROR", None, False
        return redact_secrets(f"Unexpected TinyFish client error: {exc}"), "UNEXPECTED_ERROR", None, False

    def _execute_with_retry(self, operation: str, fn: Callable[[], Any]) -> TinyFishCallResult:
        if not self.is_configured and self._sdk_client is None:
            msg = "TINYFISH_API_KEY is missing. Add it to .env to enable live discovery."
            self._log_db(operation=operation, status="failed", duration_ms=0, error_message=msg)
            return TinyFishCallResult(ok=False, error_message=msg, error_code="MISSING_CONFIG")

        attempts = self.max_retries + 1
        start_total = time.perf_counter()
        last_result: Optional[TinyFishCallResult] = None

        for attempt in range(attempts):
            try:
                data = fn()
                elapsed_ms = int((time.perf_counter() - start_total) * 1000)
                self._log_db(operation=operation, status="success", duration_ms=elapsed_ms, http_status=200)
                return TinyFishCallResult(ok=True, data=data, duration_ms=elapsed_ms, http_status=200)
            except Exception as exc:
                msg, code, status, retryable = self._classify_exception(exc)
                elapsed_ms = int((time.perf_counter() - start_total) * 1000)
                last_result = TinyFishCallResult(
                    ok=False,
                    error_message=msg,
                    error_code=code,
                    http_status=status,
                    duration_ms=elapsed_ms,
                    retryable=retryable,
                )
                if retryable and attempt < attempts - 1:
                    wait_s = self._extract_retry_after(exc) if isinstance(exc, RateLimitError) else min(8.0, 0.75 * (2**attempt))
                    logger.warning(
                        "TinyFish %s attempt %d/%d failed (%s); retrying in %.2fs",
                        operation,
                        attempt + 1,
                        attempts,
                        code,
                        wait_s,
                    )
                    time.sleep(wait_s)
                    continue
                self._log_db(
                    operation=operation,
                    status="failed",
                    duration_ms=elapsed_ms,
                    http_status=status,
                    error_message=msg,
                    details={"error_code": code},
                )
                return last_result

        return last_result or TinyFishCallResult(ok=False, error_message="Unknown TinyFish failure", error_code="UNKNOWN")

    # ------------------------------------------------------------------
    # Connection & Health Test
    # ------------------------------------------------------------------
    def test_connection(self) -> TinyFishCallResult:
        """Verify TinyFish authentication and connectivity using documented read endpoints."""
        if not self.is_configured and self._sdk_client is None:
            return TinyFishCallResult(
                ok=False,
                error_message="TINYFISH_API_KEY is not configured.",
                error_code="MISSING_CONFIG",
            )

        def _probe() -> Dict[str, Any]:
            client = self._get_client()
            try:
                wallet = client.wallet.get()
                return {
                    "authenticated": True,
                    "endpoint": "/v1/wallet",
                    "wallet": wallet.model_dump(mode="json") if hasattr(wallet, "model_dump") else str(wallet),
                }
            except (NotFoundError, PermissionDeniedError):
                runs = client.runs.list(limit=1)
                return {
                    "authenticated": True,
                    "endpoint": "/v1/runs?limit=1",
                    "runs_checked": len(getattr(runs, "data", []) or []),
                }

        return self._execute_with_retry("test_connection", _probe)

    # ------------------------------------------------------------------
    # TinySearch
    # ------------------------------------------------------------------
    def search(
        self,
        query: str,
        *,
        purpose: Optional[str] = None,
        location: Optional[str] = None,
        language: Optional[str] = "en",
        include_domains: Optional[str] = None,
        exclude_domains: Optional[str] = None,
        after_date: Optional[str] = None,
        before_date: Optional[str] = None,
        recency_minutes: Optional[int] = None,
        page: int = 0,
    ) -> TinyFishCallResult:
        """Execute a TinySearch query using client.search.query()."""
        cleaned_query = (query or "").strip()
        if not cleaned_query:
            return TinyFishCallResult(ok=False, error_message="Search query cannot be empty.", error_code="INVALID_INPUT")

        def _do_search():
            client = self._get_client()
            return client.search.query(
                query=cleaned_query,
                purpose=purpose,
                location=location or None,
                language=language or None,
                include_domains=include_domains or None,
                exclude_domains=exclude_domains or None,
                after_date=after_date or None,
                before_date=before_date or None,
                recency_minutes=recency_minutes,
                page=page,
            )

        res = self._execute_with_retry("tinysearch.query", _do_search)
        if res.ok and res.data is not None:
            raw_results = getattr(res.data, "results", []) or []
            res.metadata["query"] = cleaned_query
            res.metadata["total_results"] = getattr(res.data, "total_results", len(raw_results))
            res.metadata["result_count"] = len(raw_results)
        return res

    # ------------------------------------------------------------------
    # TinyAgent (Synchronous, Streaming, and Async Queue/Poll)
    # ------------------------------------------------------------------
    def run_agent(
        self,
        *,
        url: str,
        goal: str,
        browser_profile: str = "lite",
        country_code: Optional[str] = None,
        max_steps: int = 25,
        max_duration_seconds: int = 120,
        output_schema: Optional[Dict[str, Any]] = None,
        capture_html: bool = False,
        on_progress: Optional[Callable[[str], None]] = None,
        use_streaming: bool = True,
    ) -> TinyFishCallResult:
        """Run TinyAgent browser automation against a live URL."""
        if not url or not goal:
            return TinyFishCallResult(ok=False, error_message="Both url and goal are required.", error_code="INVALID_INPUT")

        profile_enum = BrowserProfile.STEALTH if browser_profile == "stealth" else BrowserProfile.LITE
        proxy_cfg = ProxyConfig(enabled=True, country_code=country_code) if country_code else None
        agent_cfg = AgentConfig(max_steps=max_steps, max_duration_seconds=max_duration_seconds)
        capture_cfg = CaptureConfig(html=True) if capture_html else None

        if use_streaming:
            return self._run_agent_stream(
                url=url,
                goal=goal,
                browser_profile=profile_enum,
                proxy_config=proxy_cfg,
                agent_config=agent_cfg,
                capture_config=capture_cfg,
                output_schema=output_schema,
                on_progress=on_progress,
            )

        def _do_run():
            client = self._get_client()
            return client.agent.run(
                url=url,
                goal=goal,
                browser_profile=profile_enum,
                proxy_config=proxy_cfg,
                agent_config=agent_cfg,
                capture_config=capture_cfg,
                output_schema=output_schema,
            )

        res = self._execute_with_retry("tinyagent.run", _do_run)
        if res.ok and res.data is not None:
            resp = res.data
            res.run_id = getattr(resp, "run_id", "") or ""
            res.steps_taken = getattr(resp, "num_of_steps", 0) or 0
            status = str(getattr(resp, "status", ""))
            if status != str(RunStatus.COMPLETED):
                err = getattr(resp, "error", None)
                err_msg = getattr(err, "message", f"TinyAgent ended with status {status}") if err else f"TinyAgent ended with status {status}"
                res.ok = False
                res.error_message = redact_secrets(err_msg)
                res.error_code = getattr(err, "code", None) or status
            else:
                res.data = getattr(resp, "result", None)
        return res

    def _run_agent_stream(
        self,
        *,
        url: str,
        goal: str,
        browser_profile: BrowserProfile,
        proxy_config: Optional[ProxyConfig],
        agent_config: Optional[AgentConfig],
        capture_config: Optional[CaptureConfig],
        output_schema: Optional[Dict[str, Any]],
        on_progress: Optional[Callable[[str], None]],
    ) -> TinyFishCallResult:
        if not self.is_configured and self._sdk_client is None:
            return TinyFishCallResult(
                ok=False,
                error_message="TINYFISH_API_KEY is not configured.",
                error_code="MISSING_CONFIG",
            )

        start = time.perf_counter()
        run_id = ""
        streaming_url = ""
        steps = 0
        final_result: Any = None
        final_status = ""
        final_error_msg = ""
        final_error_code = ""

        try:
            client = self._get_client()
            with client.agent.stream(
                url=url,
                goal=goal,
                browser_profile=browser_profile,
                proxy_config=proxy_config,
                agent_config=agent_config,
                capture_config=capture_config,
                output_schema=output_schema,
            ) as stream:
                for event in stream:
                    if isinstance(event, StartedEvent):
                        run_id = event.run_id
                    elif isinstance(event, StreamingUrlEvent):
                        streaming_url = event.streaming_url
                    elif isinstance(event, ProgressEvent):
                        steps += 1
                        if on_progress:
                            on_progress(event.purpose)
                    elif isinstance(event, CompleteEvent):
                        run_id = event.run_id or run_id
                        final_status = str(event.status)
                        if str(event.status) == str(RunStatus.COMPLETED):
                            final_result = event.result_json
                        else:
                            err = event.error
                            final_error_msg = redact_secrets(
                                err.message if err else f"TinyAgent stream ended with status {event.status}"
                            )
                            final_error_code = (err.code if err and err.code else str(event.status))

            duration_ms = int((time.perf_counter() - start) * 1000)
            if final_status == str(RunStatus.COMPLETED):
                self._log_db(
                    operation="tinyagent.stream",
                    status="success",
                    duration_ms=duration_ms,
                    http_status=200,
                    details={"run_id": run_id, "steps": steps},
                )
                return TinyFishCallResult(
                    ok=True,
                    data=final_result,
                    duration_ms=duration_ms,
                    http_status=200,
                    run_id=run_id,
                    steps_taken=steps,
                    streaming_url=streaming_url,
                )

            msg = final_error_msg or "TinyAgent stream closed without completion."
            self._log_db(
                operation="tinyagent.stream",
                status="failed",
                duration_ms=duration_ms,
                error_message=msg,
                details={"run_id": run_id, "error_code": final_error_code},
            )
            return TinyFishCallResult(
                ok=False,
                error_message=msg,
                error_code=final_error_code or "INCOMPLETE_STREAM",
                duration_ms=duration_ms,
                run_id=run_id,
                steps_taken=steps,
                streaming_url=streaming_url,
            )
        except Exception as exc:
            msg, code, status, retryable = self._classify_exception(exc)
            duration_ms = int((time.perf_counter() - start) * 1000)
            self._log_db(
                operation="tinyagent.stream",
                status="failed",
                duration_ms=duration_ms,
                http_status=status,
                error_message=msg,
                details={"run_id": run_id, "error_code": code},
            )
            return TinyFishCallResult(
                ok=False,
                error_message=msg,
                error_code=code,
                http_status=status,
                duration_ms=duration_ms,
                retryable=retryable,
                run_id=run_id,
                steps_taken=steps,
                streaming_url=streaming_url,
            )

    def queue_agent(
        self,
        *,
        url: str,
        goal: str,
        browser_profile: str = "lite",
        output_schema: Optional[Dict[str, Any]] = None,
        max_steps: int = 25,
    ) -> TinyFishCallResult:
        """Queue an asynchronous TinyAgent run and return its run_id."""
        profile_enum = BrowserProfile.STEALTH if browser_profile == "stealth" else BrowserProfile.LITE
        agent_cfg = AgentConfig(max_steps=max_steps)

        def _do_queue():
            return self._get_client().agent.queue(
                url=url,
                goal=goal,
                browser_profile=profile_enum,
                agent_config=agent_cfg,
                output_schema=output_schema,
            )

        res = self._execute_with_retry("tinyagent.queue", _do_queue)
        if res.ok and res.data is not None:
            res.run_id = getattr(res.data, "run_id", "") or ""
        return res

    def poll_run(self, run_id: str, *, timeout_seconds: float = 90.0, poll_interval: float = 2.5) -> TinyFishCallResult:
        """Poll `client.runs.get(run_id)` until completion or timeout."""
        deadline = time.perf_counter() + timeout_seconds
        while time.perf_counter() < deadline:
            res = self._execute_with_retry("runs.get", lambda: self._get_client().runs.get(run_id))
            if not res.ok:
                return res
            run: Run = res.data
            if run.status == RunStatus.COMPLETED:
                return TinyFishCallResult(
                    ok=True,
                    data=run.result,
                    run_id=run.run_id,
                    duration_ms=res.duration_ms,
                    streaming_url=run.streaming_url or "",
                )
            if run.status in (RunStatus.FAILED, RunStatus.CANCELLED):
                err_msg = run.error.message if run.error else f"Run {run.status}"
                return TinyFishCallResult(
                    ok=False,
                    error_message=redact_secrets(err_msg),
                    error_code=run.error.code if run.error and run.error.code else str(run.status),
                    run_id=run.run_id,
                    duration_ms=res.duration_ms,
                )
            time.sleep(poll_interval)

        return TinyFishCallResult(
            ok=False,
            error_message=f"Polling run {run_id} timed out after {timeout_seconds:.0f}s.",
            error_code="POLL_TIMEOUT",
            run_id=run_id,
        )

    def fetch_contents(self, urls: List[str], *, purpose: Optional[str] = None, per_url_timeout_ms: int = 20000) -> TinyFishCallResult:
        """Fetch clean Markdown content from up to 10 URLs using TinyFish Fetch API."""
        if not urls:
            return TinyFishCallResult(ok=False, error_message="No URLs provided to fetch.", error_code="INVALID_INPUT")
        batch = urls[:10]

        def _do_fetch():
            return self._get_client().fetch.get_contents(
                urls=batch,
                purpose=purpose,
                format="markdown",
                links=True,
                per_url_timeout_ms=per_url_timeout_ms,
            )

        return self._execute_with_retry("fetch.get_contents", _do_fetch)
