import base64
import io
import json
from pathlib import Path

import pymupdf as fitz
import pytest

from edumind.math.models import ItemStatus, PageStatus
from edumind.math.native_extractor import NativeExtractor
from edumind.math.pipeline import (
    apply_vision,
    build_dry_run_report,
    parse_pages,
    select_sample,
)
from edumind.math.models import ExtractionError
from edumind.math.vision_extractor import (
    GeminiVisionClient,
    VisionCache,
    VisionExtractor,
    VisionResponse,
    parse_vision_json,
)

GOOD = {
    "text": "Calculer $\\int_{0}^{1} x e^{x}\\,dx$.",
    "formulas": [{"latex": "$\\int_{0}^{1} x e^{x}\\,dx$", "display": False, "context": "Calculer"}],
    "unreadable": [],
}


class FakeClient:
    def __init__(self, payloads=None, error=None):
        self.payloads = list(payloads or [GOOD])
        self.error = error
        self.calls = 0

    def transcribe(self, prompt, image_png):
        self.calls += 1
        assert image_png[:4] == b"\x89PNG" and "NEVER guess" in prompt
        if self.error:
            raise self.error
        payload = self.payloads[min(self.calls - 1, len(self.payloads) - 1)]
        text = payload if isinstance(payload, str) else json.dumps(payload)
        return VisionResponse(text, {"promptTokenCount": 1000, "candidatesTokenCount": 120})


def make_pdf(path: Path, lines_per_page: list[str]) -> Path:
    doc = fitz.open()
    for line in lines_per_page:
        page = doc.new_page()
        page.insert_text((72, 100), line, fontsize=11)
    doc.save(path)
    doc.close()
    return path


def extractor(tmp_path, client):
    return VisionExtractor(client, VisionCache(tmp_path / "cache"), "gemini-test")


def test_success_is_validated_and_cached(tmp_path):
    pdf = make_pdf(tmp_path / "a.pdf", ["f(x) ="])
    client = FakeClient()
    ex = extractor(tmp_path, client)
    first = ex.extract_page(pdf, 1)
    assert first.status is PageStatus.VISION_OK and first.backend == "vision"
    [item] = first.items
    assert item.latex == r"\int_{0}^{1} x e^{x}\,dx" and item.status is ItemStatus.RELIABLE and item.source == "vision"
    assert first.usage["cache_hit"] is False and first.usage["promptTokenCount"] == 1000
    assert first.original_text == "f(x) ="
    second = ex.extract_page(pdf, 1)
    assert second.usage["cache_hit"] is True and client.calls == 1
    assert second.items[0].latex == item.latex
    assert ex.is_cached(pdf, 1)


def test_cache_key_changes_with_model(tmp_path):
    pdf = make_pdf(tmp_path / "a.pdf", ["x"])
    client = FakeClient()
    VisionExtractor(client, VisionCache(tmp_path / "c"), "model-a").extract_page(pdf, 1)
    VisionExtractor(client, VisionCache(tmp_path / "c"), "model-b").extract_page(pdf, 1)
    assert client.calls == 2


def test_invalid_latex_is_kept_out_and_flagged(tmp_path):
    pdf = make_pdf(tmp_path / "a.pdf", ["x"])
    bad = {"text": "t", "formulas": [{"latex": "\\frac{1}", "context": "c"}, {"latex": "x^{2}"}], "unreadable": ["bound unclear"]}
    result = extractor(tmp_path, FakeClient([bad])).extract_page(pdf, 1)
    broken, fine = result.items
    assert broken.latex is None and broken.status is ItemStatus.UNCERTAIN and broken.validation_errors
    assert fine.latex == "x^{2}" and fine.status is ItemStatus.RELIABLE
    assert "latex_invalid" in result.reasons and any(r.startswith("unreadable:") for r in result.reasons)


def test_fenced_json_is_accepted():
    data = parse_vision_json("```json\n" + json.dumps(GOOD) + "\n```")
    assert data["formulas"][0]["latex"].startswith("$")


@pytest.mark.parametrize("latex", [r"\sqrt{x}", r"\(x\)", r"\frac{a}{b}", r"\theta+\overrightarrow{AB}"])
def test_latex_with_single_backslashes_is_repaired(latex):
    # Real Gemini reply, page 44 (2026-12-26): "Invalid \\escape" made the whole page fail.
    raw = '{"text": "Soit $' + latex + '$", "formulas": [{"latex": "' + latex + '", "display": false}]}'
    data = parse_vision_json(raw)
    assert data["formulas"][0]["latex"] == latex and data["text"] == f"Soit ${latex}$"


def test_a_correct_reply_keeps_its_line_breaks():
    text = "Soit\nu une suite et $\\frac{a}{b}$"
    assert parse_vision_json(json.dumps({"text": text}))["text"] == text


@pytest.mark.parametrize("raw", ["not json", "[]", json.dumps({"formulas": []}), json.dumps({"text": "t", "formulas": "x"}), json.dumps({"text": "t", "formulas": [{"nolatex": 1}]})])
def test_malformed_responses_fail_without_inventing(tmp_path, raw):
    pdf = make_pdf(tmp_path / "a.pdf", ["x"])
    ex = extractor(tmp_path, FakeClient([raw]))
    result = ex.extract_page(pdf, 1)
    assert result.status is PageStatus.VISION_FAILED and result.items == [] and result.text == ""
    assert result.reasons and result.reasons[0].startswith("vision_error")
    assert not ex.is_cached(pdf, 1)  # failures are never cached


def test_client_error_is_reported_not_raised(tmp_path):
    pdf = make_pdf(tmp_path / "a.pdf", ["x"])
    result = extractor(tmp_path, FakeClient(error=RuntimeError("Gemini request failed: HTTP 429"))).extract_page(pdf, 1)
    assert result.status is PageStatus.VISION_FAILED and "HTTP 429" in result.reasons[0]


def test_corrupt_cache_entry_is_a_miss(tmp_path):
    pdf = make_pdf(tmp_path / "a.pdf", ["x"])
    client = FakeClient()
    ex = extractor(tmp_path, client)
    ex.extract_page(pdf, 1)
    for f in (tmp_path / "cache").glob("*.json"):
        f.write_text("{broken", encoding="utf-8")
    assert ex.extract_page(pdf, 1).status is PageStatus.VISION_OK and client.calls == 2


def test_apply_vision_budget_failure_and_cache_handling(tmp_path):
    pdf = make_pdf(tmp_path / "a.pdf", ["f(x) =", "g(x) =", "h(x) =", "Bonjour tout le monde ici"])
    native = list(NativeExtractor().extract_pages(pdf, [1, 2, 3, 4]))
    assert [r.status for r in native] == [PageStatus.NEEDS_VISION] * 3 + [PageStatus.CLEAN]
    client = FakeClient()
    ex = extractor(tmp_path, client)
    merged = apply_vision(pdf, native, {1, 2, 3}, ex, max_calls=1)
    assert client.calls == 1
    assert [r.status for r in merged] == [PageStatus.VISION_OK, PageStatus.NEEDS_VISION, PageStatus.NEEDS_VISION, PageStatus.CLEAN]
    assert "vision_budget_exhausted" in merged[1].reasons
    # page 1 is now cached: it must not count against the budget on a re-run
    native = list(NativeExtractor().extract_pages(pdf, [1, 2, 3, 4]))
    merged = apply_vision(pdf, native, {1, 2}, ex, max_calls=1)
    assert client.calls == 2 and merged[1].status is PageStatus.VISION_OK
    # a failing page keeps its native flag and records the error
    bad = extractor(tmp_path / "other", FakeClient(error=RuntimeError("boom")))
    native = list(NativeExtractor().extract_pages(pdf, [3]))
    [kept] = apply_vision(pdf, native, {3}, bad, max_calls=5)
    assert kept.status is PageStatus.NEEDS_VISION and any("boom" in r for r in kept.reasons)


def test_dry_run_report_counts_and_estimates(tmp_path):
    pdf = make_pdf(tmp_path / "a.pdf", ["f(x) =", "Bonjour tout le monde ici", "g(x) ="])
    native = list(NativeExtractor().extract_pages(pdf, [1, 2, 3]))
    report = build_dry_run_report(pdf, native, 130, cached_pages={3}, max_vision_pages=5, sample=1)
    assert report["needs_vision_pages"] == 2 and report["already_cached"] == 1
    assert report["api_calls_if_all_flagged"] == 1 and report["full_run_allowed_by_cap"] is True
    assert report["estimate_all_flagged"]["input_tokens"] > 0
    assert report["needs_vision_reason_pages"]["dangling_operator"] == 2
    assert len(report["sample_pages"]) == 1


def test_parse_pages_and_sample():
    assert parse_pages(None, 5) == [1, 2, 3, 4, 5]
    assert parse_pages("2-3,5,3", 5) == [2, 3, 5]
    for bad in ("0", "6", "3-2", "a", "1,,2", "2-x"):
        with pytest.raises(ExtractionError):
            parse_pages(bad, 5)
    assert select_sample(list(range(1, 101)), 4) == [13, 38, 63, 88]
    assert select_sample([3, 5], 10) == [3, 5] and select_sample([3, 5], 0) == []


def test_gemini_client_requires_api_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        GeminiVisionClient("gemini-test")


def test_gemini_provider_sends_inline_image_and_records_usage(monkeypatch):
    from edumind.rag import providers

    seen = {}

    class Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(request, timeout):
        seen["body"] = json.loads(request.data)
        body = {"candidates": [{"content": {"parts": [{"text": "{}"}]}}], "usageMetadata": {"promptTokenCount": 7}}
        return Response(json.dumps(body).encode())

    monkeypatch.setattr(providers, "urlopen", fake_urlopen)
    provider = providers.GeminiProvider("m", api_key="k")
    assert provider.generate_with_image("p", b"\x89PNGdata") == "{}"
    parts = seen["body"]["contents"][0]["parts"]
    assert parts[0] == {"text": "p"}
    assert base64.b64decode(parts[1]["inline_data"]["data"]) == b"\x89PNGdata"
    assert provider.last_usage == {"promptTokenCount": 7}
    assert provider.generate("hello") == "{}" and seen["body"]["contents"][0]["parts"] == [{"text": "hello"}]


def test_gemini_client_max_retries_is_configurable(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    assert GeminiVisionClient("m")._provider.max_retries == 3  # default unchanged
    assert GeminiVisionClient("m", max_retries=0)._provider.max_retries == 0


def test_zero_retries_means_one_request_per_failing_page(monkeypatch):
    """With --max-retries 0 a 503 costs exactly one HTTP request (the default retries 3 times)."""
    from urllib.error import HTTPError

    from edumind.rag import providers

    attempts = []

    def failing_urlopen(request, timeout):
        attempts.append(1)
        raise HTTPError("u", 503, "unavailable", {}, None)

    monkeypatch.setattr(providers, "urlopen", failing_urlopen)
    monkeypatch.setattr(providers.time, "sleep", lambda s: None)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    with pytest.raises(RuntimeError, match="HTTP 503"):
        GeminiVisionClient("m", max_retries=0).transcribe("p", b"x")
    assert len(attempts) == 1
    attempts.clear()
    with pytest.raises(RuntimeError, match="HTTP 503"):
        GeminiVisionClient("m").transcribe("p", b"x")
    assert len(attempts) == 4  # documents the default: 1 + 3 retries


def test_gemini_error_includes_google_reason_and_redacts_key(monkeypatch):
    from urllib.error import HTTPError

    from edumind.rag import providers

    def failing_urlopen(request, timeout):
        body = io.BytesIO(json.dumps({"error": {"message": "The model is overloaded. key=SECRETKEY123"}}).encode())
        raise HTTPError("u", 503, "unavailable", {}, body)

    monkeypatch.setattr(providers, "urlopen", failing_urlopen)
    with pytest.raises(RuntimeError) as info:
        providers.GeminiProvider("m", api_key="SECRETKEY123", max_retries=0).generate("p")
    text = str(info.value)
    assert "HTTP 503" in text and "overloaded" in text and "SECRETKEY123" not in text


def test_gemini_error_without_body_keeps_plain_message(monkeypatch):
    from urllib.error import HTTPError

    from edumind.rag import providers

    monkeypatch.setattr(providers, "urlopen", lambda r, timeout: (_ for _ in ()).throw(HTTPError("u", 404, "nf", {}, None)))
    with pytest.raises(RuntimeError) as info:
        providers.GeminiProvider("m", api_key="k", max_retries=0).generate("p")
    assert str(info.value) == "Gemini request failed: HTTP 404"


def test_gemini_timeout_is_configurable_and_default_unchanged(monkeypatch):
    from edumind.rag import providers

    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    assert GeminiVisionClient("m")._provider.timeout == 60
    assert GeminiVisionClient("m", timeout=170)._provider.timeout == 170
    seen = {}

    class Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(request, timeout):
        seen["timeout"] = timeout
        return Response(json.dumps({"candidates": [{"content": {"parts": [{"text": "{}"}]}}]}).encode())

    monkeypatch.setattr(providers, "urlopen", fake_urlopen)
    providers.GeminiProvider("m", api_key="k", timeout=170).generate("p")
    assert seen["timeout"] == 170
