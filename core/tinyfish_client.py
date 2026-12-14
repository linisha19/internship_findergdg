"""Production TinyFish API client wrapping TinySearch, TinyFetch, TinyAgent, and Runs."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from types import SimpleNamespace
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
from utils.date_utils import utc_now_iso
from utils.logger import get_logger, redact_secrets

logger = get_logger(__name__)

TINYFISH_SEARCH_ENDPOINT = "https://api.search.tinyfish.ai"
TINYFISH_FETCH_ENDPOINT = "https://api.fetch.tinyfish.ai"
TINYFISH_AGENT_BASE_URL = "https://agent.tinyfish.ai"
TINYFISH_AGENT_SSE_ENDPOINT = "https://agent.tinyfish.ai/v1/automation/run-sse"

_UNSUPPORTED_SCHEMA_FIELDS = frozenset(
    {
        "description",
        "title",
        "$schema",
        "$id",
        "examples",
        "default",
        "additionalProperties",
        "anyOf",
        "oneOf",
        "allOf",
        "$ref",
        "nullable",
    }
)
_SUPPORTED_SCHEMA_TYPES = frozenset({"object", "array", "string", "number", "integer", "boolean"})


def validate_tinyfish_output_schema(schema: Any) -> tuple[bool, str]:
    """Validate that an output_schema uses only the JSON Schema subset supported by TinyFish."""
    if not isinstance(schema, dict):
        return False, "Invalid TinyFish output_schema: schema must be a JSON object."
    if schema.get("type") != "object":
        return False, "Invalid TinyFish output_schema: root type must be 'object'."
    props = schema.get("properties")
    if not isinstance(props, dict) or not props:
        return False, "Invalid TinyFish output_schema: root 'properties' must be a non-empty object."

    def _walk(node: Any, path: str) -> Optional[str]:
        if not isinstance(node, dict):
            return f"Invalid TinyFish output_schema: schema node at {path} must be an object."
        for bad_key in _UNSUPPORTED_SCHEMA_FIELDS:
            if bad_key in node:
                return f'Invalid TinyFish output_schema: field "{bad_key}" is not supported at {path}.'
        node_type = node.get("type")
        if node_type not in _SUPPORTED_SCHEMA_TYPES:
            return f"Invalid TinyFish output_schema: unsupported or missing type {node_type!r} at {path}."
        if "enum" in node:
            enum_vals = node.get("enum")
            if not isinstance(enum_vals, list) or not enum_vals:
                return f"Invalid TinyFish output_schema: 'enum' at {path} must be a non-empty list."
        if node_type == "object":
            sub_props = node.get("properties")
            if not isinstance(sub_props, dict) or not sub_props:
                return f"Invalid TinyFish output_schema: object at {path} must define non-empty 'properties'."
            if "required" in node:
                req_fields = node.get("required")
                if not isinstance(req_fields, list) or not all(isinstance(r, str) for r in req_fields):
                    return f"Invalid TinyFish output_schema: 'required' at {path} must be a list of strings."
                unknown_req = [r for r in req_fields if r not in sub_props]
                if unknown_req:
                    return (
                        f"Invalid TinyFish output_schema: 'required' at {path} references "
                        f"unknown properties {unknown_req}."
                    )
            for key, sub_node in sub_props.items():
                err = _walk(sub_node, f"{path}/properties/{key}")
                if err:
                    return err
        elif node_type == "array":
            items = node.get("items")
            if not isinstance(items, dict):
                return f"Invalid TinyFish output_schema: array at {path} must define an 'items' schema object."
            err = _walk(items, f"{path}/items")
            if err:
                return err
        return None

    err = _walk(schema, "#")
    if err:
        return False, err
    return True, ""


def _canonical_fetch_cache_key(url: str) -> str:
    return (url or "").strip().split("#", 1)[0].rstrip("/")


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
    """Reusable TinyFish API client for TinySearch, TinyFetch, and TinyAgent automation."""

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: int = 2,
        fetch_cache_ttl_seconds: float = 900.0,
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
            None if (not raw_base or raw_base.rstrip("/") == TINYFISH_AGENT_BASE_URL) else raw_base.rstrip("/")
        )
        self.display_base_url = raw_base or TINYFISH_AGENT_BASE_URL
        self.timeout = float(timeout if timeout is not None else self.config.tinyfish_timeout_seconds)
        self.max_retries = max(0, int(max_retries))
        self.fetch_cache_ttl_seconds = max(0.0, float(fetch_cache_ttl_seconds))
        self.db = db
        self._sdk_client = sdk_client
        self._fetch_cache: Dict[str, tuple[float, Any]] = {}

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key)

    def _get_client(self) -> TinyFish:
        if self._sdk_client is not None:
            return self._sdk_client
        if not self.api_key:
            raise ValueError("TINYFISH_API_KEY is not configured. Set it in your .env file.")
        # Pass max_retries=0 to the underlying SDK so TinyFishClient retains single-layer,
        # deterministic retry control (and never retries paid Agent calls repeatedly).
        self._sdk_client = TinyFish(
            api_key=self.api_key,
            base_url=self._sdk_base_url,
            timeout=self.timeout,
            max_retries=0,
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
                error_message=redact_secrets(error_message),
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
            return "TinyFish API authentication failed (HTTP 401). Please check TINYFISH_API_KEY.", "AUTH_ERROR", 401, False
        if isinstance(exc, PaymentRequiredError):
            return (
                "TinyFish API allowance exhausted or payment required (HTTP 402) on your TinyFish account.",
                "PAYMENT_REQUIRED",
                402,
                False,
            )
        if isinstance(exc, PermissionDeniedError):
            return (
                redact_secrets(f"TinyFish permission or access restriction (HTTP 403): {exc.message}"),
                "PERMISSION_DENIED",
                403,
                False,
            )
        if isinstance(exc, BadRequestError):
            return redact_secrets(f"Invalid TinyFish request (HTTP 400): {exc.message}"), exc.code or "BAD_REQUEST", 400, False
        if isinstance(exc, NotFoundError):
            return redact_secrets(f"TinyFish resource not found (HTTP 404): {exc.message}"), "NOT_FOUND", 404, False
        if isinstance(exc, RateLimitError):
            if self._is_daily_allowance_exhausted(exc):
                return (
                    "TinyFish daily free allowance exhausted (HTTP 429). Resets at 00:00 UTC or enable wallet billing.",
                    "FREE_ALLOWANCE_EXHAUSTED",
                    429,
                    False,
                )
            return "TinyFish rate limit reached (HTTP 429). Please slow down requests.", "RATE_LIMIT", 429, True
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

    def _execute_with_retry(
        self,
        operation: str,
        fn: Callable[[], Any],
        *,
        max_retries_override: Optional[int] = None,
    ) -> TinyFishCallResult:
        if not self.is_configured and self._sdk_client is None:
            msg = "TINYFISH_API_KEY is missing. Add it to .env to enable live discovery."
            self._log_db(operation=operation, status="failed", duration_ms=0, error_message=msg)
            return TinyFishCallResult(ok=False, error_message=msg, error_code="MISSING_CONFIG")

        retries = self.max_retries if max_retries_override is None else max(0, int(max_retries_override))
        attempts = retries + 1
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
        """Verify TinyFish authentication and connectivity via a lightweight Search API call."""
        if not self.is_configured and self._sdk_client is None:
            return TinyFishCallResult(
                ok=False,
                error_message="TINYFISH_API_KEY is not configured.",
                error_code="MISSING_CONFIG",
            )

        def _probe() -> Dict[str, Any]:
            client = self._get_client()
            search_resp = client.search.query(query="internship", language="en", page=0)
            results = getattr(search_resp, "results", []) or []
            payload: Dict[str, Any] = {
                "authenticated": True,
                "endpoint": TINYFISH_SEARCH_ENDPOINT,
                "result_count": len(results),
                "tested_at": utc_now_iso(),
                "agent_tested": False,
            }
            # Best-effort wallet metadata check; never fail connectivity if wallet route is restricted.
            try:
                wallet = client.wallet.get()
                if wallet is not None:
                    payload["wallet"] = wallet.model_dump(mode="json") if hasattr(wallet, "model_dump") else str(wallet)
            except Exception:
                pass
            return payload

        return self._execute_with_retry("test_connection", _probe, max_retries_override=0)

    # ------------------------------------------------------------------
    # TinySearch (https://api.search.tinyfish.ai)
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
    # TinyFetch (https://api.fetch.tinyfish.ai)
    # ------------------------------------------------------------------
    def fetch_contents(
        self,
        urls: List[str],
        *,
        purpose: Optional[str] = None,
        per_url_timeout_ms: int = 20000,
        use_cache: bool = True,
    ) -> TinyFishCallResult:
        """Fetch clean Markdown content from URLs (in batches of 10) using TinyFish Fetch API."""
        cleaned_urls: List[str] = []
        seen_batch: set[str] = set()
        for u in urls or []:
            s = (u or "").strip()
            key = _canonical_fetch_cache_key(s)
            if s and key not in seen_batch:
                seen_batch.add(key)
                cleaned_urls.append(s)

        if not cleaned_urls:
            return TinyFishCallResult(ok=False, error_message="No URLs provided to fetch.", error_code="INVALID_INPUT")

        now = time.monotonic()
        cached_results: List[Any] = []
        uncached_urls: List[str] = []
        for u in cleaned_urls:
            ckey = _canonical_fetch_cache_key(u)
            entry = self._fetch_cache.get(ckey) if (use_cache and self.fetch_cache_ttl_seconds > 0) else None
            if entry is not None and (now - entry[0]) < self.fetch_cache_ttl_seconds:
                cached_results.append(entry[1])
            else:
                uncached_urls.append(u)

        if not uncached_urls:
            return TinyFishCallResult(
                ok=True,
                data=SimpleNamespace(results=cached_results, errors=[]),
                http_status=200,
                duration_ms=0,
                metadata={"cache_hits": len(cached_results), "fetched_live": 0},
            )

        all_results = list(cached_results)
        all_errors: List[Any] = []
        total_duration = 0
        last_error_res: Optional[TinyFishCallResult] = None

        for i in range(0, len(uncached_urls), 10):
            batch = uncached_urls[i : i + 10]

            def _do_fetch(batch_urls: List[str] = batch):
                return self._get_client().fetch.get_contents(
                    urls=batch_urls,
                    purpose=purpose,
                    format="markdown",
                    links=True,
                    per_url_timeout_ms=per_url_timeout_ms,
                )

            batch_res = self._execute_with_retry("tinyfetch.get_contents", _do_fetch)
            total_duration += batch_res.duration_ms
            if not batch_res.ok:
                last_error_res = batch_res
                if batch_res.error_code in {"AUTH_ERROR", "PAYMENT_REQUIRED", "PERMISSION_DENIED", "MISSING_CONFIG"}:
                    return batch_res
                continue

            batch_results = getattr(batch_res.data, "results", []) or []
            batch_errors = getattr(batch_res.data, "errors", []) or []
            for item in batch_results:
                all_results.append(item)
                if use_cache and self.fetch_cache_ttl_seconds > 0:
                    item_url = getattr(item, "url", "") if not isinstance(item, dict) else item.get("url", "")
                    if item_url:
                        self._fetch_cache[_canonical_fetch_cache_key(str(item_url))] = (time.monotonic(), item)
            all_errors.extend(batch_errors)

        if not all_results and last_error_res is not None and not all_errors:
            return last_error_res

        return TinyFishCallResult(
            ok=True,
            data=SimpleNamespace(results=all_results, errors=all_errors),
            http_status=200,
            duration_ms=total_duration,
            metadata={"cache_hits": len(cached_results), "fetched_live": len(uncached_urls)},
        )

    # ------------------------------------------------------------------
    # TinyAgent (https://agent.tinyfish.ai/v1/automation/run-sse)
    # ------------------------------------------------------------------
    def run_agent(
        self,
        *,
        url: str,
        goal: str,
        browser_profile: str = "lite",
        country_code: Optional[str] = None,
        max_duration_seconds: Optional[int] = None,
        output_schema: Optional[Dict[str, Any]] = None,
        capture_html: bool = False,
        on_progress: Optional[Callable[[str], None]] = None,
        use_streaming: bool = True,
    ) -> TinyFishCallResult:
        """Run TinyAgent browser automation against a live URL using account-standard limits."""
        if not url or not goal:
            return TinyFishCallResult(ok=False, error_message="Both url and goal are required.", error_code="INVALID_INPUT")

        if output_schema is not None:
            valid_schema, schema_err = validate_tinyfish_output_schema(output_schema)
            if not valid_schema:
                self._log_db(operation="tinyagent.validate_schema", status="failed", duration_ms=0, error_message=schema_err)
                return TinyFishCallResult(
                    ok=False,
                    error_message=schema_err,
                    error_code="INVALID_SCHEMA",
                    retryable=False,
                )

        profile_enum = BrowserProfile.STEALTH if browser_profile == "stealth" else BrowserProfile.LITE
        proxy_cfg = ProxyConfig(enabled=True, country_code=country_code) if country_code else None
        # Never set max_steps (beta-gated); omit agent_config unless max_duration_seconds is explicitly requested.
        agent_cfg = (
            AgentConfig(max_duration_seconds=int(max_duration_seconds))
            if max_duration_seconds is not None and int(max_duration_seconds) > 0
            else None
        )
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

        # Do not repeatedly retry paid Agent requests.
        res = self._execute_with_retry("tinyagent.run", _do_run, max_retries_override=0)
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
        stream_started = False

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
                        stream_started = True
                        run_id = event.run_id
                    elif isinstance(event, StreamingUrlEvent):
                        stream_started = True
                        streaming_url = event.streaming_url
                    elif isinstance(event, ProgressEvent):
                        stream_started = True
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
                            final_error_code = err.code if err and err.code else str(event.status)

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
                    metadata={"stream_started": stream_started},
                )

            failure = TinyFishCallResult(
                ok=False,
                error_message=final_error_msg or "TinyAgent stream closed without completion.",
                error_code=final_error_code or "INCOMPLETE_STREAM",
                duration_ms=duration_ms,
                run_id=run_id,
                steps_taken=steps,
                streaming_url=streaming_url,
                metadata={"stream_started": stream_started},
            )
        except Exception as exc:
            msg, code, status, retryable = self._classify_exception(exc)
            duration_ms = int((time.perf_counter() - start) * 1000)
            failure = TinyFishCallResult(
                ok=False,
                error_message=msg,
                error_code=code,
                http_status=status,
                duration_ms=duration_ms,
                retryable=retryable,
                run_id=run_id,
                steps_taken=steps,
                streaming_url=streaming_url,
                metadata={"stream_started": stream_started},
            )

        self._log_db(
            operation="tinyagent.stream",
            status="failed",
            duration_ms=failure.duration_ms,
            http_status=failure.http_status,
            error_message=failure.error_message,
            details={"run_id": failure.run_id, "error_code": failure.error_code},
        )
        return failure

    def queue_agent(
        self,
        *,
        url: str,
        goal: str,
        browser_profile: str = "lite",
        output_schema: Optional[Dict[str, Any]] = None,
    ) -> TinyFishCallResult:
        """Queue an asynchronous TinyAgent run and return its run_id."""
        if output_schema is not None:
            valid_schema, schema_err = validate_tinyfish_output_schema(output_schema)
            if not valid_schema:
                return TinyFishCallResult(
                    ok=False,
                    error_message=schema_err,
                    error_code="INVALID_SCHEMA",
                    retryable=False,
                )

        profile_enum = BrowserProfile.STEALTH if browser_profile == "stealth" else BrowserProfile.LITE

        def _do_queue():
            return self._get_client().agent.queue(
                url=url,
                goal=goal,
                browser_profile=profile_enum,
                agent_config=None,
                output_schema=output_schema,
            )

        res = self._execute_with_retry("tinyagent.queue", _do_queue, max_retries_override=0)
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


def test_tinyfish_connection(
    *,
    config: Optional[AppConfig] = None,
    db: Optional[DatabaseManager] = None,
    client: Optional[TinyFishClient] = None,
) -> Dict[str, Any]:
    """Perform a real authenticated Search API check and return a safe status summary."""
    cfg = config or get_config()
    tf = client or TinyFishClient(config=cfg, db=db)
    configured = tf.is_configured or (tf._sdk_client is not None)

    last_success = ""
    if db is not None:
        try:
            for row in db.list_api_logs(limit=30):
                if row.get("service") == "tinyfish" and row.get("status") == "success":
                    last_success = row.get("created_at") or ""
                    break
        except Exception:
            pass

    if not configured:
        return {
            "ok": False,
            "api_key_configured": "No",
            "authentication": "Invalid",
            "api_connectivity": "Failed",
            "last_successful_test": last_success or "Never",
            "error_category": "MISSING_CONFIG",
            "safe_error_message": "TINYFISH_API_KEY is not configured.",
            "agent_tested": False,
            "endpoint": TINYFISH_SEARCH_ENDPOINT,
            "duration_ms": 0,
        }

    res = tf.test_connection()
    if res.ok:
        tested_at = (res.data or {}).get("tested_at") if isinstance(res.data, dict) else ""
        return {
            "ok": True,
            "api_key_configured": "Yes",
            "authentication": "Valid",
            "api_connectivity": "Connected",
            "last_successful_test": tested_at or utc_now_iso(),
            "error_category": "",
            "safe_error_message": "",
            "agent_tested": False,
            "endpoint": (res.data or {}).get("endpoint", TINYFISH_SEARCH_ENDPOINT) if isinstance(res.data, dict) else TINYFISH_SEARCH_ENDPOINT,
            "duration_ms": res.duration_ms,
            "wallet": (res.data or {}).get("wallet") if isinstance(res.data, dict) else None,
        }

    auth_status = "Invalid" if res.error_code in {"AUTH_ERROR", "MISSING_CONFIG"} else "Unknown"
    return {
        "ok": False,
        "api_key_configured": "Yes",
        "authentication": auth_status,
        "api_connectivity": "Failed",
        "last_successful_test": last_success or "Never",
        "error_category": res.error_code or "UNKNOWN",
        "safe_error_message": redact_secrets(res.error_message),
        "agent_tested": False,
        "endpoint": TINYFISH_SEARCH_ENDPOINT,
        "duration_ms": res.duration_ms,
    }


def test_tinyfish_extraction(
    url: str,
    *,
    config: Optional[AppConfig] = None,
    db: Optional[DatabaseManager] = None,
    client: Optional[TinyFishClient] = None,
    role_hints: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Run one controlled TinyAgent extraction against a single public internship URL and validate all stages."""
    from core.extraction_engine import ExtractionEngine
    from core.tinyagent_engine import INTERNSHIP_PAGE_SCHEMA, TinyAgentEngine
    from core.tinysearch_engine import CandidateListing, classify_source
    from utils.security import validate_external_url

    ok_url, norm_url, bad_reason = validate_external_url(url)
    if not ok_url:
        return {
            "ok": False,
            "url": url,
            "steps_verified": {
                "api_request_accepted": False,
                "browser_automation_started": False,
                "page_accessed": False,
                "data_extracted": False,
                "structured_response_received": False,
                "extracted_record_validated": False,
            },
            "error_category": "INVALID_URL",
            "safe_error_message": f"Invalid target URL: {bad_reason}",
            "listings": [],
            "run_id": "",
            "duration_ms": 0,
        }

    cfg = config or get_config()
    tf = client or TinyFishClient(config=cfg, db=db)
    dom, src_type, src_rel = classify_source(norm_url)
    cand = CandidateListing(
        url=norm_url,
        title="Controlled TinyAgent Extraction Test",
        snippet="",
        source_domain=dom,
        source_type=src_type if src_type != "Official Career Page" else "Official ATS",
        source_reliability=src_rel,
        mode_tag="discover",
    )

    progress_events: List[str] = []
    goal = TinyAgentEngine._build_extraction_goal(cand, role_hints or ["Software Engineering Intern"])
    res = tf.run_agent(
        url=norm_url,
        goal=goal,
        browser_profile="lite",
        output_schema=INTERNSHIP_PAGE_SCHEMA,
        on_progress=progress_events.append,
        use_streaming=True,
    )

    payload = TinyAgentEngine._coerce_agent_payload(res.data) if res.ok else {}
    listings_raw = payload.get("listings") if isinstance(payload, dict) else None
    has_structured = isinstance(payload, dict) and bool(payload) and (
        isinstance(listings_raw, list) or any(payload.get(k) for k in ("role_title", "title", "company"))
    )

    validated_listings = []
    if res.ok and has_structured:
        outcome = TinyAgentEngine(tf, max_workers=1)._build_outcome_from_result(cand, res)
        if outcome.ok:
            validated_listings = ExtractionEngine(llm_client=None).extract_from_outcomes(
                [outcome],
                search_mode="discover",
                use_llm_enrichment=False,
            )

    page_status = str(payload.get("page_status") or "").lower() if isinstance(payload, dict) else ""
    request_accepted = res.ok or bool(res.run_id) or bool((res.metadata or {}).get("stream_started"))
    automation_started = res.ok or bool(res.run_id) or res.steps_taken > 0 or bool(res.streaming_url)
    page_accessed = res.ok and page_status not in {"error", "captcha_blocked", "login_required"}
    data_extracted = bool(listings_raw) or bool(validated_listings)
    record_validated = len(validated_listings) > 0

    return {
        "ok": res.ok and record_validated,
        "url": norm_url,
        "steps_verified": {
            "api_request_accepted": request_accepted,
            "browser_automation_started": automation_started,
            "page_accessed": page_accessed,
            "data_extracted": data_extracted,
            "structured_response_received": has_structured,
            "extracted_record_validated": record_validated,
        },
        "error_category": "" if (res.ok and record_validated) else (res.error_code or ("VALIDATION_FAILED" if res.ok else "AGENT_FAILURE")),
        "safe_error_message": "" if (res.ok and record_validated) else (
            redact_secrets(res.error_message) if not res.ok else "Response did not yield a validated internship record."
        ),
        "listings": validated_listings,
        "run_id": res.run_id,
        "steps_taken": res.steps_taken,
        "progress_events": progress_events,
        "duration_ms": res.duration_ms,
    }
