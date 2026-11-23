"""``edumind math-structure``: build structured math blocks (native extraction only, no API calls)."""

from __future__ import annotations

import argparse
import collections
import sys
from pathlib import Path

import pymupdf as fitz

from edumind.config import Settings

from .models import ExtractionError
from .native_extractor import NativeExtractor
from .pipeline import parse_pages
from .structure import build_structure, write_jsonl


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="edumind math-structure", description="Build structured math blocks from a PDF")
    p.add_argument("pdf_path", type=Path)
    p.add_argument("--pages", help="1-based pages, e.g. 170-190,215 (default: all)")
    p.add_argument("--output", type=Path, help="JSONL output path (default: <math output dir>/<pdf>.structure.jsonl)")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = Settings.from_environment()
    try:
        try:
            with fitz.open(args.pdf_path) as doc:
                total = len(doc)
        except Exception as error:
            raise ExtractionError(f"Cannot open PDF '{args.pdf_path}': {error}") from error
        pages = parse_pages(args.pages, total)
        extractions = list(NativeExtractor().extract_pages(args.pdf_path, pages))
        blocks = build_structure(args.pdf_path, extractions)
        out = args.output or settings.math_output_directory / f"{args.pdf_path.stem.replace(' ', '_')}.structure.jsonl"
        count = write_jsonl(blocks, out)
    except ExtractionError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2
    types = collections.Counter(b.block_type for b in blocks)
    status = collections.Counter(b.status for b in blocks)
    print(f"Wrote {count} blocks from {len(pages)} pages to {out}")
    print("Block types:", dict(types))
    print("Block status (weakest item):", dict(status))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
