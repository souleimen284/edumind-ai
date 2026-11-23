import json
from pathlib import Path

import pymupdf as fitz
import pytest

from edumind.math import cli
from edumind.math.vision_extractor import VisionResponse


def make_pdf(path: Path, lines: list[str]) -> Path:
    doc = fitz.open()
    for line in lines:
        doc.new_page().insert_text((72, 100), line, fontsize=11)
    doc.save(path)
    doc.close()
    return path


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("EDUMIND_MATH_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("EDUMIND_MATH_OUTPUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    return tmp_path


class Boom:
    def __init__(self, *a, **k):
        raise AssertionError("the API must not be touched")


def test_dry_run_writes_nothing_and_never_calls_the_api(env, monkeypatch, capsys):
    pdf = make_pdf(env / "a.pdf", ["f(x) =", "Bonjour tout le monde", "g(x) ="])
    monkeypatch.setattr(cli, "GeminiVisionClient", Boom)
    assert cli.main([str(pdf), "--dry-run", "--sample", "1", "--backend", "vision", "--vision-fallback"]) == 0
    out = capsys.readouterr().out
    assert "Pages needing vision: 2" in out and "API calls" in out
    assert not (env / "out").exists()


def test_dry_run_json_report(env, capsys):
    pdf = make_pdf(env / "a.pdf", ["f(x) =", "Bonjour"])
    assert cli.main([str(pdf), "--dry-run", "--json", "--pages", "1-2"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["pages_scanned"] == 2 and report["needs_vision_pages"] == 1


def test_native_default_writes_jsonl_with_original_text(env, monkeypatch, capsys):
    pdf = make_pdf(env / "my book.pdf", ["f(x) =", "Bonjour tout le monde"])
    monkeypatch.setattr(cli, "GeminiVisionClient", Boom)  # native must not need vision
    assert cli.main([str(pdf), "--pages", "1-2"]) == 0
    lines = (env / "out" / "my_book.native.jsonl").read_text(encoding="utf-8").splitlines()
    records = [json.loads(line) for line in lines]
    assert [r["page_number"] for r in records] == [1, 2]
    assert records[0]["status"] == "needs_vision" and records[0]["original_text"] == "f(x) ="
    assert records[1]["status"] == "clean"


def test_pages_option_limits_the_run(env):
    pdf = make_pdf(env / "a.pdf", ["x", "y", "z"])
    assert cli.main([str(pdf), "--pages", "2"]) == 0
    records = [json.loads(l) for l in (env / "out" / "a.native.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r["page_number"] for r in records] == [2]


def test_invalid_pages_and_missing_pdf_exit_cleanly(env, capsys):
    pdf = make_pdf(env / "a.pdf", ["x"])
    assert cli.main([str(pdf), "--pages", "5"]) == 2
    assert "outside 1-1" in capsys.readouterr().err
    assert cli.main([str(env / "nope.pdf")]) == 2


def test_vision_over_cap_is_refused_before_any_call(env, monkeypatch, capsys):
    pdf = make_pdf(env / "a.pdf", ["f(x) =", "g(x) =", "h(x) ="])
    monkeypatch.setattr(cli, "GeminiVisionClient", Boom)
    assert cli.main([str(pdf), "--vision-fallback", "--max-vision-pages", "2"]) == 2
    assert "Refusing to run" in capsys.readouterr().err
    assert not (env / "out").exists()


def test_vision_without_api_key_is_a_clear_error(env, monkeypatch, capsys):
    pdf = make_pdf(env / "a.pdf", ["f(x) ="])
    monkeypatch.delenv("GEMINI_API_KEY")
    assert cli.main([str(pdf), "--vision-fallback"]) == 2
    assert "GEMINI_API_KEY" in capsys.readouterr().err


def test_vision_fallback_with_sample_runs_within_budget_and_keeps_native_info(env, monkeypatch, capsys):
    pdf = make_pdf(env / "a.pdf", ["f(x) =", "g(x) =", "h(x) =", "Bonjour tout le monde"])
    calls = []

    class Fake:
        def __init__(self, model, api_key=None):
            pass

        def transcribe(self, prompt, image):
            calls.append(1)
            payload = {"text": "t", "formulas": [{"latex": "f(x)=x^{2}"}], "unreadable": []}
            return VisionResponse(json.dumps(payload), {"promptTokenCount": 5})

    monkeypatch.setattr(cli, "GeminiVisionClient", Fake)
    assert cli.main([str(pdf), "--vision-fallback", "--sample", "1", "--max-vision-pages", "1"]) == 0
    assert len(calls) == 1
    records = [json.loads(l) for l in (env / "out" / "a.native_vision.jsonl").read_text(encoding="utf-8").splitlines()]
    statuses = [r["status"] for r in records]
    assert statuses.count("vision_ok") == 1 and statuses.count("needs_vision") == 2 and statuses[-1] == "clean"
    vision = next(r for r in records if r["status"] == "vision_ok")
    assert vision["usage"]["native_status"] == "needs_vision" and vision["original_text"].endswith(" =")
    # second run: the sampled page is served from cache, no new call
    assert cli.main([str(pdf), "--vision-fallback", "--sample", "1", "--max-vision-pages", "1"]) == 0
    assert len(calls) == 1


def test_ingestion_cli_dispatches_math_extract(env, monkeypatch, capsys):
    from edumind.ingestion import cli as ingestion_cli

    pdf = make_pdf(env / "a.pdf", ["x"])
    assert ingestion_cli.main(["math-extract", str(pdf), "--dry-run"]) == 0
    assert "Dry run" in capsys.readouterr().out


def test_cli_max_retries_option_defaults_to_provider_default():
    assert cli.build_parser().parse_args(["x.pdf", "--max-retries", "0"]).max_retries == 0
    assert cli.build_parser().parse_args(["x.pdf"]).max_retries is None


def test_cli_timeout_option_defaults_to_none():
    assert cli.build_parser().parse_args(["x.pdf", "--timeout", "170"]).timeout == 170
    assert cli.build_parser().parse_args(["x.pdf"]).timeout is None
