"""``edumind math-chunk``: build and measure math chunks with the real tokenizer (no embeddings, no API)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pymupdf as fitz

from edumind.config import Settings

from .chunking import MAX_PIECES, TARGET_WORDS, chunk_report, load_piece_counter, math_chunks_for_pdf
from .models import ExtractionError
from .pipeline import parse_pages


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="edumind math-chunk", description="Build math chunks and check the embedder limit")
    p.add_argument("pdf_path", type=Path)
    p.add_argument("--course-id", default="math")
    p.add_argument("--pages", help="1-based pages, e.g. 170-190,215 (default: all)")
    p.add_argument("--max-pieces", type=int, default=MAX_PIECES, help="hard limit in word pieces (default 256)")
    p.add_argument("--target-words", type=int, default=TARGET_WORDS)
    p.add_argument("--model", help="tokenizer/embedding model (default: EDUMIND_EMBEDDING_MODEL)")
    p.add_argument("--output", type=Path, help="JSONL path (default: <math output dir>/<pdf>.chunks.jsonl)")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = Settings.from_environment()
    model = args.model or settings.embedding_model
    try:
        try:
            with fitz.open(args.pdf_path) as doc:
                total = len(doc)
        except Exception as error:
            raise ExtractionError(f"Cannot open PDF '{args.pdf_path}': {error}") from error
        pages = parse_pages(args.pages, total)
        count = load_piece_counter(model)
        chunks = math_chunks_for_pdf(args.pdf_path, args.course_id, count, pages, args.max_pieces, args.target_words)
    except (ExtractionError, RuntimeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2
    out = args.output or settings.math_output_directory / f"{args.pdf_path.stem.replace(' ', '_')}.chunks.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as handle:
        for chunk in chunks:
            handle.write(json.dumps({"text": chunk.page_content, "metadata": chunk.metadata}, ensure_ascii=False, sort_keys=True) + "\n")
    report = chunk_report(chunks, count, args.max_pieces)
    print(f"Wrote {report['chunks']} chunks to {out} (tokenizer: {model})")
    print(f"Word pieces per chunk: min {report['pieces_min']}, median {report['pieces_median']:.0f}, max {report['pieces_max']} (limit {args.max_pieces})")
    print(f"Words per chunk (median): {report['words_median']:.0f}")
    print(f"Chunks over the limit: {report['over_limit']} ({report['over_limit_share']:.0%})")
    print(f"Chunks with a split line: {report['split_unit_chunks']}")
    print("Chunk status (weakest formula on its lines):", report["chunk_status"])
    return 0 if report["over_limit"] == 0 else 3


if __name__ == "__main__":
    raise SystemExit(main())
