"""Reproducibility check for the math chunking pipeline (read-only on every index).

Compares the SHA-256 of regenerated chunk files with a previous one, and recomputes the chunk-set
fingerprint that ``ChromaKnowledgeBase.add_documents`` uses for chunk ids
(``{course_id}:{fingerprint[:16]}:{index}``) to confirm the chunks in a JSONL file are exactly the
chunks stored in a Chroma index. The index is read through SQLite in read-only mode; nothing is
written to it.

    python scripts/check_chunk_reproducibility.py --previous OLD.jsonl --runs RUN1.jsonl RUN2.jsonl --index data/chroma_db
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

from langchain_core.documents import Document

from edumind.ingestion.vector_store import ChromaKnowledgeBase


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_documents(path: Path) -> list[Document]:
    documents = []
    with Path(path).open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            documents.append(Document(page_content=row["text"], metadata=row["metadata"]))
    return documents


def index_id_prefixes(index_dir: Path, course_id: str) -> list[str]:
    """Distinct '<course>:<fingerprint16>' prefixes of the chunk ids stored in the index (read-only)."""
    uri = f"file:{Path(index_dir).resolve().as_posix()}/chroma.sqlite3?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    try:
        rows = connection.execute("select embedding_id from embeddings").fetchall()
    finally:
        connection.close()
    prefixes = {row[0].rsplit(":", 1)[0] for row in rows if row[0].startswith(f"{course_id}:")}
    return sorted(prefixes)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--previous", type=Path, required=True)
    parser.add_argument("--runs", type=Path, nargs="+", required=True)
    parser.add_argument("--index", type=Path, help="Chroma folder to compare chunk ids with (read-only)")
    parser.add_argument("--course-id", default="math")
    args = parser.parse_args(argv)

    previous = sha256_file(args.previous)
    print(f"previous  {previous}  {args.previous}")
    hashes = []
    for run in args.runs:
        digest = sha256_file(run)
        hashes.append(digest)
        print(f"run       {digest}  {run}  identical to previous: {digest == previous}")
    all_equal = len(set(hashes + [previous])) == 1
    print(f"all files byte-identical: {all_equal}")

    fingerprint = ChromaKnowledgeBase._document_fingerprint(load_documents(args.previous))
    expected = f"{args.course_id}:{fingerprint[:16]}"
    print(f"chunk-set fingerprint of the previous file: {fingerprint}")
    print(f"expected chunk id prefix: {expected}")
    same_index = None
    if args.index:
        prefixes = index_id_prefixes(args.index, args.course_id)
        print(f"id prefixes found in index {args.index}: {prefixes}")
        same_index = prefixes == [expected]
        print(f"index chunk ids match the chunks in the file: {same_index}")
    ok = all_equal and same_index is not False
    print("RESULT:", "DETERMINISTIC" if ok else "NOT REPRODUCED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
