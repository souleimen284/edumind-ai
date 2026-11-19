"""Report the embedder's REAL input limit and how much of each indexed chunk it can see.

Milestone 6 prerequisite: the chunking profile must be derived from the configured
``max_seq_length``, not from the model card. Run from the project root:

    python scripts/check_embedder_limits.py --course-id <course_id>
"""

from __future__ import annotations

import argparse
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from edumind.config import Settings  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--course-id", help="measure the chunks already indexed for this course")
    args = parser.parse_args()
    settings = Settings.from_environment()

    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(settings.embedding_model)
    tokenizer = model.tokenizer
    print(f"model                       : {settings.embedding_model}")
    print(f"SentenceTransformer max_seq_length (what encode() truncates at): {model.max_seq_length}")
    print(f"tokenizer.model_max_length  : {tokenizer.model_max_length}")
    print(f"configured chunk_size/overlap (approximate tokens): {settings.chunk_size}/{settings.chunk_overlap}")

    if not args.course_id:
        return 0
    from edumind.ingestion.embeddings import SentenceTransformerEmbeddings
    from edumind.ingestion.vector_store import ChromaKnowledgeBase

    kb = ChromaKnowledgeBase(settings.chroma_persist_directory, SentenceTransformerEmbeddings(settings.embedding_model))
    docs = kb.get_documents(args.course_id)
    if not docs:
        print(f"No chunks found for course '{args.course_id}'.")
        return 1
    pieces = [len(tokenizer(d.page_content, add_special_tokens=True, truncation=False)["input_ids"]) for d in docs]
    limit = model.max_seq_length
    truncated = [p for p in pieces if p > limit]
    seen = [min(p, limit) / p for p in pieces]
    print(f"\nchunks measured             : {len(pieces)}")
    print(f"word pieces per chunk       : median {statistics.median(pieces):.0f}, max {max(pieces)}")
    print(f"chunks longer than the limit: {len(truncated)} ({len(truncated) / len(pieces):.0%})")
    print(f"median share of a chunk the embedder actually sees: {statistics.median(seen):.0%}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
