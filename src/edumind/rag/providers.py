"""Configurable LLM providers (Groq via groq_provider.py, Gemini here) behind one factory."""

import base64
import json
import logging
import os
import time
from abc import ABC, abstractmethod
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


logger = logging.getLogger("edumind.llm")
SLOW_CALL_SECONDS = 8.0


class LLMError(RuntimeError):
    """A model call failed. Subclasses RuntimeError so existing handlers (HTTP 502, quiz 422) still apply.

    ``kind`` is one of: rate_limit, quota, auth, model_unavailable, timeout, network, server, bad_request,
    invalid_response, incomplete_response, config. The message is safe to show to a user (never the key).
    """

    def __init__(self, message: str, kind: str = "server", status: int | None = None) -> None:
        super().__init__(message)
        self.kind = kind
        self.status = status


class LLMProvider(ABC):
    @abstractmethod
    def generate(self, prompt: str) -> str:
        """Generate text from a prompt."""


class GeminiProvider(LLMProvider):
    def __init__(
        self,
        model: str = "gemini-3.5-flash",
        api_key: str | None = None,
        max_retries: int = 3,
        timeout: float = 60,
        max_total_seconds: float | None = None,
    ) -> None:
        self.api_key = api_key or os.getenv("GEMINI_API_KEY")
        if not self.api_key:
            raise RuntimeError("GEMINI_API_KEY is required for the Gemini provider")
        if max_retries < 0:
            raise ValueError("max_retries must be non-negative")
        self.model = model
        self.max_retries = max_retries
        self.timeout = timeout
        # Optional overall budget for one call (all attempts and waits). Without it a hung connection can
        # cost (max_retries + 1) x timeout, several minutes, before the caller sees any error.
        self.max_total_seconds = max_total_seconds

    def generate(self, prompt: str) -> str:
        return self._call([{"text": prompt}])

    def generate_with_image(self, prompt: str, image: bytes, mime_type: str = "image/png") -> str:
        """Send a prompt plus one inline image (used by Milestone 6 math extraction)."""
        part = {"inline_data": {"mime_type": mime_type, "data": base64.b64encode(image).decode()}}
        return self._call([{"text": prompt}, part])

    def _error_detail(self, error: HTTPError) -> str:
        """Google's own error reason (trimmed, key redacted) so 429/503/404 can be told apart."""
        try:
            message = json.loads(error.read()).get("error", {}).get("message", "")
        except Exception:  # body missing or not JSON: keep the plain status message
            return ""
        message = str(message).replace(self.api_key, "***").replace("\n", " ").strip()
        return f" ({message[:200]})" if message else ""

    def _call(self, parts: list[dict]) -> str:
        self.last_usage: dict = {}
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
            f"?key={self.api_key}"
        )
        payload = json.dumps(
            {
                "contents": [{"parts": parts}],
                "generationConfig": {"responseMimeType": "application/json"},
            }
        ).encode()
        request = Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        started = time.monotonic()
        for attempt in range(self.max_retries + 1):
            remaining = None if self.max_total_seconds is None else self.max_total_seconds - (time.monotonic() - started)
            if remaining is not None and attempt and remaining <= 1:
                raise RuntimeError(f"Gemini request failed: no answer within {self.max_total_seconds:.0f} s")
            attempt_timeout = self.timeout if remaining is None else max(1.0, min(self.timeout, remaining))
            try:
                with urlopen(request, timeout=attempt_timeout) as response:
                    body = json.loads(response.read())
                break
            except HTTPError as error:
                retryable = error.code == 429 or 500 <= error.code < 600
                if not retryable or attempt == self.max_retries:
                    raise RuntimeError(f"Gemini request failed: HTTP {error.code}{self._error_detail(error)}") from error
                time.sleep(min(2**attempt, 8))
            except (URLError, TimeoutError) as error:
                if attempt == self.max_retries or (
                    self.max_total_seconds is not None and time.monotonic() - started >= self.max_total_seconds
                ):
                    detail = str(error).replace(self.api_key, "***") or type(error).__name__
                    raise RuntimeError(f"Gemini request failed: {detail}") from error
                time.sleep(min(2**attempt, 8))
        elapsed = time.monotonic() - started
        if elapsed > SLOW_CALL_SECONDS or attempt:
            # Only slow or retried calls are logged (never the prompt or the key): this is what makes
            # a slow tutor reply diagnosable from the server console.
            logger.warning("Gemini call took %.1f s after %d retr%s (model %s)", elapsed, attempt,
                           "y" if attempt == 1 else "ies", self.model)
        usage = body.get("usageMetadata") if isinstance(body, dict) else None
        if isinstance(usage, dict):
            self.last_usage = usage
        try:
            return body["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError, TypeError) as error:
            raise RuntimeError("Gemini returned an unexpected response shape") from error


PROVIDERS = ("groq", "gemini")


def _make_gemini(model: str) -> LLMProvider:
    # Chat and quiz calls: fail within about a minute with a clear error instead of hanging.
    return GeminiProvider(model, max_retries=2, timeout=30, max_total_seconds=60)


def _make_groq(model: str) -> LLMProvider:
    from .groq_provider import GroqProvider  # lazy: langchain-groq is only needed when Groq is used

    return GroqProvider(model)


_FACTORIES = {"gemini": _make_gemini, "groq": _make_groq}


def create_llm_provider(provider: str, model: str) -> LLMProvider:
    """Central LLM factory. Add a provider by registering a factory in ``_FACTORIES``."""
    factory = _FACTORIES.get(provider.strip().lower())
    if factory is None:
        raise ValueError(f"Unsupported LLM provider '{provider}'. Supported providers: {', '.join(PROVIDERS)}")
    return factory(model)
