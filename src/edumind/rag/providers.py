"""Configurable LLM providers with a real Gemini implementation."""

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
    ) -> None:
        self.api_key = api_key or os.getenv("GEMINI_API_KEY")
        if not self.api_key:
            raise RuntimeError("GEMINI_API_KEY is required for the Gemini provider")
        if max_retries < 0:
            raise ValueError("max_retries must be non-negative")
        self.model = model
        self.max_retries = max_retries
        self.timeout = timeout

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
            try:
                with urlopen(request, timeout=self.timeout) as response:
                    body = json.loads(response.read())
                break
            except HTTPError as error:
                retryable = error.code == 429 or 500 <= error.code < 600
                if not retryable or attempt == self.max_retries:
                    raise RuntimeError(f"Gemini request failed: HTTP {error.code}{self._error_detail(error)}") from error
                time.sleep(min(2**attempt, 8))
            except (URLError, TimeoutError) as error:
                if attempt == self.max_retries:
                    raise RuntimeError(f"Gemini request failed: {error}") from error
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


def create_llm_provider(provider: str, model: str) -> LLMProvider:
    if provider.lower() == "gemini":
        return GeminiProvider(model)
    raise ValueError(f"Unsupported LLM provider '{provider}'. Supported providers: gemini")
