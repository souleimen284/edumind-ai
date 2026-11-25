"""Groq provider built on langchain-groq (ChatGroq), with typed errors and bounded retries."""

import logging
import os
import time

from .providers import SLOW_CALL_SECONDS, LLMError, LLMProvider

logger = logging.getLogger("edumind.llm")

DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"
MAX_RETRY_AFTER = 20.0  # never sleep longer than this for a per-minute rate limit


def _is_daily_quota(message: str) -> bool:
    lowered = message.lower()
    return any(marker in lowered for marker in ("per day", "(tpd)", "(rpd)", "daily"))


class GroqProvider(LLMProvider):
    def __init__(
        self,
        model: str = DEFAULT_GROQ_MODEL,
        api_key: str | None = None,
        max_retries: int = 2,
        timeout: float = 30,
        max_total_seconds: float | None = 60,
        base_url: str | None = None,
        client: object | None = None,
    ) -> None:
        self.api_key = api_key or os.getenv("GROQ_API_KEY")
        if not self.api_key and client is None:
            raise LLMError(
                "GROQ_API_KEY is not set. Set it in your environment (or .env) to use the Groq provider.",
                kind="config",
            )
        if max_retries < 0:
            raise ValueError("max_retries must be non-negative")
        if client is None:
            try:  # fail at startup, not on the first student question
                import groq  # noqa: F401
                import langchain_groq  # noqa: F401
            except ImportError as error:
                raise LLMError(
                    "The Groq provider needs the 'langchain-groq' package. Run: pip install -r requirements.txt",
                    kind="config",
                ) from error
        self.model = model
        self.max_retries = max_retries
        self.timeout = timeout
        self.max_total_seconds = max_total_seconds
        self.last_usage: dict = {}
        self._base_url = base_url or os.getenv("GROQ_BASE_URL") or None
        self._client = client  # injectable chat model (tests); built lazily otherwise
        self._json_client = client

    # -- client construction -------------------------------------------------------------------
    def _build(self, timeout: float):
        from langchain_groq import ChatGroq

        options: dict = {
            "model": self.model,
            "temperature": 0,
            "max_retries": 0,  # retries are handled here so quota errors are never retried blindly
            "request_timeout": timeout,
            "api_key": self.api_key,
        }
        if self._base_url:
            options["groq_api_base"] = self._base_url
        if self.model.startswith("openai/gpt-oss"):
            options["reasoning_effort"] = "low"  # keeps tutoring answers fast and token-cheap
        return ChatGroq(**options)

    def _chat(self, prompt: str, timeout: float):
        wants_json = "json" in prompt.lower()
        if self._client is not None:
            return self._client
        chat = self._build(timeout)
        return chat.bind(response_format={"type": "json_object"}) if wants_json else chat

    # -- public API ----------------------------------------------------------------------------
    def generate(self, prompt: str) -> str:
        started = time.monotonic()
        attempt = 0
        while True:
            remaining = None if self.max_total_seconds is None else self.max_total_seconds - (time.monotonic() - started)
            attempt_timeout = self.timeout if remaining is None else max(1.0, min(self.timeout, remaining))
            try:
                text = self._invoke(prompt, attempt_timeout)
                break
            except LLMError as error:
                delay = self._retry_delay(error, attempt)
                spent = time.monotonic() - started
                budget_left = None if self.max_total_seconds is None else self.max_total_seconds - spent
                if delay is None or attempt >= self.max_retries or (budget_left is not None and budget_left <= delay + 1):
                    raise
                time.sleep(delay)
                attempt += 1
        elapsed = time.monotonic() - started
        if elapsed > SLOW_CALL_SECONDS or attempt:
            logger.warning("Groq call took %.1f s after %d retr%s (model %s)", elapsed, attempt,
                           "y" if attempt == 1 else "ies", self.model)
        return text

    # -- internals -----------------------------------------------------------------------------
    def _invoke(self, prompt: str, timeout: float) -> str:
        try:
            message = self._chat(prompt, timeout).invoke(prompt)
        except LLMError:
            raise
        except Exception as error:  # SDK / transport errors are translated to typed errors
            raise self._translate(error) from error
        content = getattr(message, "content", message)
        if isinstance(content, list):  # content blocks
            content = "".join(part.get("text", "") if isinstance(part, dict) else str(part) for part in content)
        metadata = getattr(message, "response_metadata", None) or {}
        usage = getattr(message, "usage_metadata", None)
        if isinstance(usage, dict):
            self.last_usage = usage
        if not isinstance(content, str) or not content.strip():
            if metadata.get("finish_reason") == "length":
                raise LLMError("Groq stopped before finishing its answer (token limit reached).", kind="incomplete_response")
            raise LLMError("Groq returned an empty response.", kind="invalid_response")
        if metadata.get("finish_reason") == "length":
            raise LLMError("Groq stopped before finishing its answer (token limit reached).", kind="incomplete_response")
        return content

    def _redact(self, text: str) -> str:
        return text.replace(self.api_key, "***") if self.api_key else text

    def _translate(self, error: Exception) -> LLMError:
        import groq

        detail = self._redact(str(error)).replace("\n", " ").strip()
        status = getattr(error, "status_code", None)
        if isinstance(error, groq.RateLimitError):
            if _is_daily_quota(detail):
                err = LLMError("Groq daily quota exhausted for this model (HTTP 429). Try again after it resets, "
                               "or switch model/provider.", kind="quota", status=429)
            else:
                err = LLMError("Groq rate limit reached (HTTP 429). Wait a moment and retry.", kind="rate_limit", status=429)
            err.retry_after = self._retry_after(error)  # type: ignore[attr-defined]
            return err
        if isinstance(error, (groq.AuthenticationError, groq.PermissionDeniedError)):
            return LLMError(f"Groq rejected the API key (HTTP {status}). Check GROQ_API_KEY.", kind="auth", status=status)
        if isinstance(error, groq.NotFoundError):
            return LLMError(f"Groq model '{self.model}' is unavailable (HTTP 404). Check LLM_MODEL.",
                            kind="model_unavailable", status=404)
        if isinstance(error, groq.APITimeoutError):
            return LLMError("Groq did not answer in time.", kind="timeout")
        if isinstance(error, groq.APIConnectionError):
            return LLMError("Could not reach Groq (network error).", kind="network")
        if isinstance(error, groq.InternalServerError) or (isinstance(status, int) and status >= 500):
            return LLMError(f"Groq service error (HTTP {status}).", kind="server", status=status)
        if status == 413:
            return LLMError("The request is too large for the Groq model's per-minute token limit (HTTP 413).",
                            kind="bad_request", status=413)
        if isinstance(error, groq.APIStatusError):
            return LLMError(f"Groq rejected the request (HTTP {status}): {detail[:200]}", kind="bad_request", status=status)
        return LLMError(f"Groq request failed: {type(error).__name__}: {detail[:200]}", kind="server")

    @staticmethod
    def _retry_after(error: Exception) -> float | None:
        response = getattr(error, "response", None)
        headers = getattr(response, "headers", None)
        try:
            return float(headers.get("retry-after")) if headers and headers.get("retry-after") else None
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _retry_delay(error: LLMError, attempt: int) -> float | None:
        """Seconds to wait before retrying, or None when a retry cannot help."""
        if error.kind == "rate_limit":  # per-minute limit: wait as long as Groq asks, within a cap
            wait = getattr(error, "retry_after", None)
            return min(max(wait if wait is not None else 2.0, 1.0), MAX_RETRY_AFTER)
        if error.kind in ("server", "timeout", "network"):
            return min(2.0 ** attempt, 8.0)
        return None  # quota (daily), auth, unavailable model, bad request, invalid/incomplete output
