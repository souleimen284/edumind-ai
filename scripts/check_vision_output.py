"""Mechanical checks on a Vision extraction file. It can NOT validate the mathematics.

Usage (repo root):  python scripts/check_vision_output.py data/math/vision_p44.jsonl

A page counts as "mechanically ok" only if it was processed by the vision backend with status
vision_ok, every item that has LaTeX passed the syntax validator, every item has page and
bounding-box provenance, and the file contains no API-key-like string. Vision is VALIDATED only
after a person has compared the printed items with the rendered PDF page (see docs/milestone6-final.md).
"""

import json
import re
import sys
from pathlib import Path

KEY_PATTERN = re.compile(r"AIza[0-9A-Za-z_\-]{20,}")


def check(path: Path) -> dict:
    raw = Path(path).read_text(encoding="utf-8")
    records = [json.loads(line) for line in raw.splitlines() if line.strip()]
    report = {"file": str(path), "records": len(records), "pages": [], "api_key_like_string_found": bool(KEY_PATTERN.search(raw))}
    for record in records:
        items = [i for i in record.get("items", []) if i.get("source") == "vision"]
        problems = []
        if record.get("backend") != "vision":
            problems.append(f"backend is {record.get('backend')!r}, not 'vision'")
        if not str(record.get("status", "")).startswith("vision_ok"):
            problems.append(f"status is {record.get('status')!r}")
            problems += [r for r in record.get("reasons", []) if "vision" in r][:3]
        if not items:
            problems.append("no vision items")
        for number, item in enumerate(items, start=1):
            if item.get("latex") and item.get("latex_valid") is not True:
                problems.append(f"item {number}: LaTeX not valid ({item.get('validation_errors')})")
            if not item.get("page_number") or not item.get("bbox") and not item.get("text"):
                problems.append(f"item {number}: missing page/provenance")
        report["pages"].append({
            "page": record.get("page_number"), "mechanically_ok": not problems, "problems": problems,
            "vision_items": [{"text": i.get("text"), "latex": i.get("latex"), "status": i.get("status")} for i in items],
        })
    report["mechanically_ok"] = bool(records) and all(p["mechanically_ok"] for p in report["pages"]) \
        and not report["api_key_like_string_found"]
    report["validated"] = False  # only a human comparison with the rendered page can set this
    return report


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    report = check(Path(argv[1]))
    print(json.dumps(report, indent=2, ensure_ascii=False))
    print("\nMANUAL CHECK REQUIRED: compare every item above with the rendered PDF page. "
          "Until then Vision stays NOT VALIDATED.")
    return 0 if report["mechanically_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
