"""The Vision output checker is mechanical only and never reports 'validated'."""

import importlib.util
import json
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_vision_output.py"
spec = importlib.util.spec_from_file_location("check_vision_output", SCRIPT)
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)


def write(tmp_path, record, extra=""):
    path = tmp_path / "v.jsonl"
    path.write_text(json.dumps(record) + "\n" + extra, encoding="utf-8")
    return path


def good_record():
    return {"page_number": 44, "backend": "vision", "status": "vision_ok", "reasons": [], "items": [
        {"page_number": 44, "source": "vision", "text": "f'(x)=2x", "latex": "f'(x)=2x", "latex_valid": True,
         "validation_errors": [], "bbox": [1, 2, 3, 4], "status": "reliable"}]}


def test_good_file_is_mechanically_ok_but_never_validated(tmp_path):
    report = checker.check(write(tmp_path, good_record()))
    assert report["mechanically_ok"] is True and report["validated"] is False


def test_failed_vision_status_is_reported(tmp_path):
    record = good_record() | {"status": "vision_failed", "reasons": ["vision_failed: HTTP 503"], "items": []}
    report = checker.check(write(tmp_path, record))
    assert report["mechanically_ok"] is False
    assert any("503" in p for p in report["pages"][0]["problems"])


def test_native_backend_does_not_count_as_vision(tmp_path):
    report = checker.check(write(tmp_path, good_record() | {"backend": "native"}))
    assert report["mechanically_ok"] is False


def test_invalid_latex_and_key_like_string_are_flagged(tmp_path):
    record = good_record()
    record["items"][0].update(latex="\\frac{1", latex_valid=False, validation_errors=["unbalanced"])
    record["reasons"] = ["error url ?key=AIza" + "x" * 30]
    report = checker.check(write(tmp_path, record))
    assert report["mechanically_ok"] is False
    assert report["api_key_like_string_found"] is True
