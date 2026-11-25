"""``edumind math-extract``: native extraction with optional, budgeted vision fallback."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pymupdf as fitz

from edumind.config import DEFAULT_MODELS, Settings

from .models import ExtractionError, PageExtraction, PageStatus
from .native_extractor import NativeExtractor
from .pipeline import (
    apply_vision,
    build_dry_run_report,
    parse_pages,
    select_sample,
)
from .vision_extractor import DEFAULT_DPI, GeminiVisionClient, VisionCache, VisionExtractor


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="edumind math-extract", description="Extract formulas from a math PDF")
    p.add_argument("pdf_path", type=Path)
    p.add_argument("--pages", help="1-based pages, e.g. 170-190,215 (default: all)")
    p.add_argument("--backend", choices=["native", "vision"], default="native")
    p.add_argument("--vision-fallback", action="store_true", help="run vision only on pages native flags as needs_vision")
    p.add_argument("--sample", type=int, help="limit vision to N evenly spread flagged pages")
    p.add_argument("--max-vision-pages", type=int, default=None, help="hard cap on API calls (default 5)")
    p.add_argument("--dry-run", action="store_true", help="analyse only: no API calls, no output file")
    p.add_argument("--output", type=Path, help="JSONL output path")
    p.add_argument("--cache-dir", type=Path)
    p.add_argument("--model", help="Gemini model for vision (default: EDUMIND_LLM_MODEL)")
    p.add_argument("--max-retries", type=int, default=None, help="Gemini retries on HTTP 429/5xx per page (default 3; 0 = one request per page)")
    p.add_argument("--timeout", type=float, default=None, help="seconds to wait for each Gemini response (default 60)")
    p.add_argument("--dpi", type=int, default=DEFAULT_DPI)
    p.add_argument("--json", action="store_true", help="print the dry-run report as JSON")
    return p


def _print_report(report: dict) -> None:
    print(f"Dry run: {report['pdf']} - {report['pages_scanned']} pages analysed (no API calls made)")
    print("Native page status:", report["status_counts"])
    print("Native items:", report["item_counts"])
    print(f"Pages needing vision: {report['needs_vision_pages']} ({report['needs_vision_share']:.0%})")
    print("Why (pages per reason, a page can have several):", report["needs_vision_reason_pages"])
    print(f"Already cached: {report['already_cached']} | API calls if all flagged were sent: {report['api_calls_if_all_flagged']}")
    print(f"Cap --max-vision-pages={report['max_vision_pages_cap']}: full run allowed = {report['full_run_allowed_by_cap']}")
    est = report.get("estimate_all_flagged")
    if est:
        print(f"Estimated tokens for ALL flagged pages: input ~{est['input_tokens']:,}, output ~{est['output_tokens_low']:,}-{est['output_tokens_high']:,}")
    if "sample_pages" in report:
        print(f"Sample pages ({len(report['sample_pages'])}): {report['sample_pages']} -> {report['sample_api_calls']} API calls")
        se = report.get("sample_estimate")
        if se:
            print(f"Sample tokens: input ~{se['input_tokens']:,}, output ~{se['output_tokens_low']:,}-{se['output_tokens_high']:,}")
    print("Assumptions:", report["assumptions"])


def _record(result: PageExtraction, native: PageExtraction | None) -> dict:
    data = result.to_dict()
    if native is not None and native is not result:
        data["native_status"] = native.status.value
        data["native_reasons"] = list(native.reasons)
        data["native_text"] = native.text
    return data


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = Settings.from_environment()
    max_pages = args.max_vision_pages if args.max_vision_pages is not None else settings.math_vision_max_pages
    # Vision extraction is Gemini-only; never reuse a Groq chat model name for it.
    model = args.model or settings.math_vision_model or DEFAULT_MODELS["gemini"]
    cache = VisionCache(args.cache_dir or settings.math_cache_directory)
    try:
        try:
            with fitz.open(args.pdf_path) as doc:
                total = len(doc)
        except Exception as error:
            raise ExtractionError(f"Cannot open PDF '{args.pdf_path}': {error}") from error
        pages = parse_pages(args.pages, total)
        native = NativeExtractor()
        native_results = list(native.extract_pages(args.pdf_path, pages))
        flagged = [r.page_number for r in native_results if r.status is PageStatus.NEEDS_VISION]

        if args.dry_run:
            probe = VisionExtractor(client=None, cache=cache, model=model, dpi=args.dpi)  # type: ignore[arg-type]
            cached = {n for n in flagged if probe.is_cached(args.pdf_path, n)}
            report = build_dry_run_report(args.pdf_path, native_results, args.dpi, cached, max_pages, args.sample)
            print(json.dumps(report, indent=1, ensure_ascii=False)) if args.json else _print_report(report)
            return 0

        use_vision = args.backend == "vision" or args.vision_fallback
        results: list[PageExtraction] = native_results
        mode = "native"
        if use_vision:
            targets = set(pages) if args.backend == "vision" else set(flagged)
            if args.sample:
                targets = set(select_sample(sorted(targets), args.sample))
            probe = VisionExtractor(client=None, cache=cache, model=model, dpi=args.dpi)  # type: ignore[arg-type]
            uncached = [n for n in sorted(targets) if not probe.is_cached(args.pdf_path, n)]
            if len(uncached) > max_pages:
                print(
                    f"Refusing to run: {len(uncached)} pages would call the Gemini API, above --max-vision-pages {max_pages}.\n"
                    "Run --dry-run first, use --sample N, or raise the cap explicitly.",
                    file=sys.stderr,
                )
                return 2
            try:
                options = {}
                if args.max_retries is not None:
                    options["max_retries"] = args.max_retries
                if args.timeout is not None:
                    options["timeout"] = args.timeout
                client = GeminiVisionClient(model, **options)
            except RuntimeError as error:
                print(f"Vision backend unavailable: {error}", file=sys.stderr)
                return 2
            vision = VisionExtractor(client, cache, model, args.dpi)
            merged = apply_vision(args.pdf_path, native_results, targets, vision, max_pages)
            results = merged
            mode = "vision" if args.backend == "vision" else "native+vision"

        out = args.output or settings.math_output_directory / f"{args.pdf_path.stem.replace(' ', '_')}.{mode.replace('+', '_')}.jsonl"
        out.parent.mkdir(parents=True, exist_ok=True)
        by_native = {r.page_number: r for r in native_results}
        with open(out, "w", encoding="utf-8") as handle:
            for r in results:
                handle.write(json.dumps(_record(r, by_native.get(r.page_number)), ensure_ascii=False) + "\n")
        counts: dict[str, int] = {}
        for r in results:
            counts[r.status.value] = counts.get(r.status.value, 0) + 1
        print(f"Wrote {len(results)} pages to {out} (mode: {mode}). Status: {counts}")
        return 0
    except ExtractionError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
