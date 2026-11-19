"""Page selection, vision budget control, dry-run reporting and the hybrid extractor."""

from __future__ import annotations

import math
from pathlib import Path

import pymupdf as fitz

from .models import ExtractionError, PageExtraction, PageStatus
from .vision_extractor import VISION_PROMPT, VisionExtractor

TOKENS_PER_TILE = 258  # Gemini documentation: 768x768 tile = 258 tokens (observed usage can be higher)
TILE = 768
PROMPT_TOKENS = len(VISION_PROMPT) // 4


def parse_pages(spec: str | None, total: int) -> list[int]:
    """Parse '1-5,9,12-14' (1-based, inclusive). None means every page."""
    if total < 1:
        raise ExtractionError("The PDF has no pages")
    if spec is None or not spec.strip():
        return list(range(1, total + 1))
    pages: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            raise ExtractionError(f"Invalid --pages value '{spec}': empty item")
        try:
            if "-" in part:
                a, b = part.split("-", 1)
                start, end = int(a), int(b)
            else:
                start = end = int(part)
        except ValueError as error:
            raise ExtractionError(f"Invalid --pages item '{part}' (use e.g. 170-190,215)") from error
        if start > end:
            raise ExtractionError(f"Invalid --pages range '{part}': start is after end")
        if start < 1 or end > total:
            raise ExtractionError(f"--pages item '{part}' is outside 1-{total}")
        pages.extend(range(start, end + 1))
    return sorted(dict.fromkeys(pages))


def select_sample(flagged_pages: list[int], count: int) -> list[int]:
    """Deterministic, evenly spread sample so every part of the book is represented."""
    pages = sorted(flagged_pages)
    if count <= 0:
        return []
    if count >= len(pages):
        return pages
    step = len(pages) / count
    return sorted({pages[int(step * i + step / 2)] for i in range(count)})


def page_reasons(result: PageExtraction) -> set[str]:
    return {r.split(":")[0] for r in result.reasons if not r.startswith("images")}


def estimate_page_tokens(pdf_path: Path, results: list[PageExtraction], dpi: int) -> dict:
    """Rough token estimate for vision calls on the given pages (no prices; the unit is tokens)."""
    total_in = total_out_low = total_out_high = 0
    with fitz.open(pdf_path) as doc:
        for r in results:
            rect = doc[r.page_number - 1].rect
            w, h = math.ceil(rect.width / 72 * dpi), math.ceil(rect.height / 72 * dpi)
            tiles = math.ceil(w / TILE) * math.ceil(h / TILE)
            total_in += tiles * TOKENS_PER_TILE + PROMPT_TOKENS
            base = max(len(r.original_text) // 4, 200)
            total_out_low += int(base * 0.8) + 150
            total_out_high += int(base * 2.0) + 800
    return {"input_tokens": total_in, "output_tokens_low": total_out_low, "output_tokens_high": total_out_high}


def build_dry_run_report(
    pdf_path: Path,
    results: list[PageExtraction],
    dpi: int,
    cached_pages: set[int],
    max_vision_pages: int,
    sample: int | None,
) -> dict:
    flagged = [r for r in results if r.status is PageStatus.NEEDS_VISION]
    reason_hist: dict[str, int] = {}
    for r in flagged:
        for reason in page_reasons(r):
            reason_hist[reason] = reason_hist.get(reason, 0) + 1
    uncached = [r for r in flagged if r.page_number not in cached_pages]
    sample_pages = select_sample([r.page_number for r in flagged], sample) if sample else []
    sample_results = [r for r in flagged if r.page_number in set(sample_pages)]
    status_counts: dict[str, int] = {}
    for r in results:
        status_counts[r.status.value] = status_counts.get(r.status.value, 0) + 1
    item_counts: dict[str, int] = {}
    for r in results:
        for it in r.items:
            key = f"{it.kind}/{it.status.value}"
            item_counts[key] = item_counts.get(key, 0) + 1
    report = {
        "pdf": pdf_path.name,
        "pages_scanned": len(results),
        "status_counts": status_counts,
        "item_counts": item_counts,
        "needs_vision_pages": len(flagged),
        "needs_vision_share": round(len(flagged) / len(results), 3) if results else 0.0,
        "needs_vision_reason_pages": dict(sorted(reason_hist.items(), key=lambda kv: -kv[1])),
        "already_cached": len([r for r in flagged if r.page_number in cached_pages]),
        "api_calls_if_all_flagged": len(uncached),
        "max_vision_pages_cap": max_vision_pages,
        "full_run_allowed_by_cap": len(uncached) <= max_vision_pages,
        "estimate_all_flagged": estimate_page_tokens(pdf_path, uncached, dpi) if uncached else {},
        "flagged_page_numbers": [r.page_number for r in flagged],
        "assumptions": (
            f"input = 258 tokens per 768px tile at {dpi} dpi + prompt; output range from native text length; "
            "real usage can be higher (see Gemini forum reports) - run the sample and read the usage fields."
        ),
    }
    if sample:
        report["sample_pages"] = sample_pages
        report["sample_api_calls"] = len([r for r in sample_results if r.page_number not in cached_pages])
        report["sample_estimate"] = estimate_page_tokens(pdf_path, sample_results, dpi) if sample_results else {}
    return report


def apply_vision(
    pdf_path: Path,
    native_results: list[PageExtraction],
    targets: set[int],
    vision: VisionExtractor,
    max_calls: int,
) -> list[PageExtraction]:
    """Replace native results by vision results for ``targets`` (never exceeding ``max_calls`` API calls).

    A failed or over-budget page keeps its native result, flagged, with the reason recorded.
    """
    merged: list[PageExtraction] = []
    calls = 0
    for base in native_results:
        if base.page_number not in targets:
            merged.append(base)
            continue
        cached = vision.is_cached(pdf_path, base.page_number)
        if not cached and calls >= max_calls:
            base.reasons.append("vision_budget_exhausted")
            merged.append(base)
            continue
        result = vision.extract_page(pdf_path, base.page_number)
        if not result.usage.get("cache_hit"):
            calls += 1
        if result.status is PageStatus.VISION_FAILED:
            base.reasons.extend(result.reasons)
            merged.append(base)
            continue
        result.usage["native_status"] = base.status.value
        result.usage["native_reasons"] = list(base.reasons)
        merged.append(result)
    return merged
