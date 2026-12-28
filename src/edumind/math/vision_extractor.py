"""Optional vision backend: transcribe a rendered page with a multimodal LLM (Gemini).

Safeguards: results are cached per page image (no repeat spend), the model is told
never to guess, every returned LaTeX string is validated, and any failure yields
``vision_failed`` with nothing invented.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator, Protocol

import pymupdf as fitz

from edumind.ingestion.text_cleaner import clean_text
from edumind.rag.jsonutil import loads_lenient

from .latex_validator import strip_math_delimiters, validate_latex
from .models import (
    ExtractionError,
    FormulaExtractor,
    ItemStatus,
    MathItem,
    PageExtraction,
    PageStatus,
)

PROMPT_VERSION = "v1"
DEFAULT_DPI = 130

VISION_PROMPT = """You are transcribing ONE page of a French high-school mathematics textbook.
Return ONLY a JSON object with this exact shape:
{
  "text": "the page text in reading order, French kept as written, every formula written inline as $...$ LaTeX",
  "formulas": [
    {"latex": "LaTeX of ONE formula without $ delimiters", "display": true or false, "context": "the few words of text around it"}
  ],
  "unreadable": ["short description of anything you could not read with certainty"]
}
Rules:
- Transcribe only what is visible. NEVER guess, complete, simplify or correct a formula.
- If a symbol, bound, exponent or fraction part is unclear, do NOT include that formula; describe it in "unreadable".
- Keep notation exactly: fractions \\frac{a}{b}, integrals \\int_{a}^{b}, limits \\lim_{x \\to +\\infty}, sums \\sum_{k=0}^{n}, vectors \\overrightarrow{AB}, Greek letters, inequalities, intervals like [0,1] or ]-\\infty, a].
- Ignore decorative headers/page numbers only if they contain no mathematics.
- Do not add explanations or solve anything."""


@dataclass
class VisionResponse:
    text: str
    usage: dict


class VisionClient(Protocol):
    def transcribe(self, prompt: str, image_png: bytes) -> VisionResponse: ...


class GeminiVisionClient:
    """Adapter over the existing GeminiProvider (same key, retries and error handling)."""

    def __init__(
        self, model: str, api_key: str | None = None, max_retries: int | None = None, timeout: float | None = None
    ) -> None:
        from edumind.rag.providers import GeminiProvider

        self.model = model
        # None keeps the provider default (3 retries on HTTP 429/5xx). 0 = exactly one request per page.
        extra = {} if max_retries is None else {"max_retries": max_retries}
        if timeout is not None:
            extra["timeout"] = timeout
        self._provider = GeminiProvider(model, api_key=api_key, **extra)

    def transcribe(self, prompt: str, image_png: bytes) -> VisionResponse:
        text = self._provider.generate_with_image(prompt, image_png, "image/png")
        return VisionResponse(text, dict(getattr(self._provider, "last_usage", {}) or {}))


class VisionCache:
    """JSON files keyed by (pdf hash, page, image hash, model, prompt version)."""

    def __init__(self, directory: Path) -> None:
        self.directory = Path(directory)

    def _path(self, key: str) -> Path:
        return self.directory / f"{key}.json"

    def get(self, key: str) -> dict | None:
        path = self._path(key)
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None  # corrupt entry is treated as a miss and overwritten on success

    def put(self, key: str, payload: dict) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        tmp = self._path(key).with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self._path(key))


def render_page_png(page, dpi: int = DEFAULT_DPI) -> bytes:
    return page.get_pixmap(dpi=dpi).tobytes("png")


def _strings(value) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, (list, dict)):
        for item in value.values() if isinstance(value, dict) else value:
            yield from _strings(item)


def _load_json(text: str):
    r"""Strict JSON first, then the LaTeX repair when the reply needs it.

    Gemini often writes LaTeX with single backslashes. \sqrt is then invalid JSON, and \frac or \theta silently turn
    into a form feed or a tab. The repair is not used on correct replies, because it can misread a line break
    followed by a word ("\nu une suite") as a Greek letter.
    """
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return loads_lenient(text)
    corrupted = any(re.search("[\b\f\r\t]", value) for value in _strings(data))
    return loads_lenient(text) if corrupted else data


def parse_vision_json(raw: str) -> dict:
    text = raw.strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    data = _load_json(text)
    if not isinstance(data, dict) or not isinstance(data.get("text"), str):
        raise ValueError("response is missing the 'text' string")
    formulas = data.get("formulas", [])
    if not isinstance(formulas, list) or not all(isinstance(f, dict) and isinstance(f.get("latex"), str) for f in formulas):
        raise ValueError("'formulas' must be a list of objects with a 'latex' string")
    unreadable = data.get("unreadable", [])
    if not isinstance(unreadable, list):
        raise ValueError("'unreadable' must be a list")
    data["formulas"], data["unreadable"] = formulas, [str(u) for u in unreadable]
    return data


class VisionExtractor(FormulaExtractor):
    name = "vision"

    def __init__(self, client: VisionClient, cache: VisionCache, model: str, dpi: int = DEFAULT_DPI) -> None:
        self.client = client
        self.cache = cache
        self.model = model
        self.dpi = dpi

    def _key(self, pdf_sha: str, number: int, image: bytes) -> str:
        image_sha = hashlib.sha256(image).hexdigest()[:16]
        safe_model = re.sub(r"[^A-Za-z0-9._-]", "_", self.model)
        return f"{pdf_sha[:12]}-p{number:04d}-{image_sha}-{safe_model}-{PROMPT_VERSION}"

    def is_cached(self, pdf_path: Path, number: int) -> bool:
        pdf_path = Path(pdf_path)
        with self._open(pdf_path) as doc:
            self._check_page(doc, number)
            image = render_page_png(doc[number - 1], self.dpi)
        return self.cache.get(self._key(_file_sha(pdf_path), number, image)) is not None

    @staticmethod
    def _open(pdf_path: Path):
        try:
            return fitz.open(pdf_path)
        except Exception as error:
            raise ExtractionError(f"Cannot open PDF '{pdf_path}': {error}") from error

    @staticmethod
    def _check_page(doc, number: int) -> None:
        if not 1 <= number <= len(doc):
            raise ExtractionError(f"Page {number} is out of range (1-{len(doc)})")

    def extract_pages(self, pdf_path: Path, pages: Iterable[int]) -> Iterator[PageExtraction]:
        pdf_path = Path(pdf_path)
        pdf_sha = _file_sha(pdf_path)
        with self._open(pdf_path) as doc:
            for number in pages:
                self._check_page(doc, number)
                page = doc[number - 1]
                original = clean_text(page.get_text("text"))
                image = render_page_png(page, self.dpi)
                yield self._transcribe(pdf_path.name, number, original, image, self._key(pdf_sha, number, image))

    def _transcribe(self, filename: str, number: int, original: str, image: bytes, key: str) -> PageExtraction:
        cached = self.cache.get(key)
        usage: dict = {"cache_hit": cached is not None, "model": self.model}
        if cached is not None:
            data = cached["data"]
            usage["usage_when_cached"] = cached.get("usage", {})
        else:
            try:
                response = self.client.transcribe(VISION_PROMPT, image)
                data = parse_vision_json(response.text)
            except (RuntimeError, ValueError, json.JSONDecodeError, OSError) as error:
                return PageExtraction(
                    number, filename, self.name, PageStatus.VISION_FAILED, original, "",
                    reasons=[f"vision_error:{type(error).__name__}:{str(error)[:120]}"], usage=usage,
                )
            usage.update(response.usage)
            self.cache.put(key, {"data": data, "usage": response.usage, "model": self.model, "prompt_version": PROMPT_VERSION})
        return self._build(filename, number, original, data, usage)

    def _build(self, filename: str, number: int, original: str, data: dict, usage: dict) -> PageExtraction:
        items: list[MathItem] = []
        for entry in data["formulas"]:
            latex = strip_math_delimiters(entry["latex"])
            result = validate_latex(latex)
            context = str(entry.get("context", ""))[:160]
            items.append(
                MathItem(
                    page_number=number,
                    kind="formula",
                    text=context,
                    latex=latex if result.valid else None,
                    source="vision",
                    status=ItemStatus.RELIABLE if result.valid else ItemStatus.UNCERTAIN,
                    reasons=() if result.valid else ("latex_invalid",),
                    latex_valid=result.valid,
                    validation_errors=result.errors,
                )
            )
        reasons = [f"unreadable:{u}"[:160] for u in data["unreadable"]]
        reasons += ["latex_invalid"] if any(i.status is ItemStatus.UNCERTAIN for i in items) else []
        return PageExtraction(
            number, filename, self.name, PageStatus.VISION_OK, original, data["text"], items, reasons, usage
        )


def _file_sha(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()
