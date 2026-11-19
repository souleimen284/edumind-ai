"""Configurable LLM providers with a real Gemini implementation."""

import json
import os
import time
from abc import ABC, abstractmethod
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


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
    ) -> None:
        self.api_key = api_key or os.getenv("GEMINI_API_KEY")
        if not self.api_key:
            raise RuntimeError("GEMINI_API_KEY is required for the Gemini provider")
        if max_retries < 0:
            raise ValueError("max_retries must be non-negative")
        self.model = model
        self.max_retries = max_retries

    def generate(self, prompt: str) -> str:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
            f"?key={self.api_key}"
        )
        payload = json.dumps(
            {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"responseMimeType": "application/json"},
            }
        ).encode()
        request = Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        for attempt in range(self.max_retries + 1):
            try:
                with urlopen(request, timeout=60) as response:
                    body = json.loads(response.read())
                break
            except HTTPError as error:
                retryable = error.code == 429 or 500 <= error.code < 600
                if not retryable or attempt == self.max_retries:
                    raise RuntimeError(f"Gemini request failed: HTTP {error.code}") from error
                time.sleep(min(2**attempt, 8))
            except (URLError, TimeoutError) as error:
                if attempt == self.max_retries:
                    raise RuntimeError(f"Gemini request failed: {error}") from error
                time.sleep(min(2**attempt, 8))
        try:
            return body["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError, TypeError) as error:
            raise RuntimeError("Gemini returned an unexpected response shape") from error


def create_llm_provider(provider: str, model: str) -> LLMProvider:
    if provider.lower() == "gemini":
        return GeminiProvider(model)
    raise ValueError(f"Unsupported LLM provider '{provider}'. Supported providers: gemini")
