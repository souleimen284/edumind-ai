"""Offline audit of the Milestone 6 Phase 2-4 artifacts (no network, no model, no API key).

Reads the extraction, structure and chunk files in data/math/ and the live Chroma index (read
from a temporary COPY, never opened in place) and checks invariants. Writes a JSON report.
Run:  python scripts/audit_m6_artifacts.py [--report evals/m6_audit/phase234_audit.json]
Nothing is changed in data/ or in the index.
"""

import argparse
import hashlib
import json
import re
import shutil
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MATH = ROOT / "data" / "math"
PRIVATE_MARK = "⟦?⟧"  # the uncertain-glyph marker used by the native extractor
SYMBOLS = {"integral": "∫", "sqrt": "√", "sum": "∑", "pi": "π", "infinity": "∞",
           "leq": "≤", "geq": "≥", "arrow": "→"}


def jl(name):
    with open(MATH / name, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle]


def sha(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def phase2(pages):
    items = [dict(item, _page=page["page_number"]) for page in pages for item in page["items"]]
    by_status = Counter(item["status"] for item in items)
    violations = {
        "reliable_without_evidence": sum(1 for i in items if i["status"] == "reliable" and not i.get("evidence")),
        "reliable_with_private_glyph_marker": sum(1 for i in items if i["status"] == "reliable" and PRIVATE_MARK in i["text"]),
        "reliable_with_invalid_latex": sum(1 for i in items if i["status"] == "reliable" and i.get("latex_valid") is False),
        "latex_present_but_not_validated": sum(1 for i in items if i.get("latex") and i.get("latex_valid") is None and i["source"] != "native"),
        "marker_item_not_flagged": sum(1 for i in items if PRIVATE_MARK in i["text"] and i["status"] == "reliable"),
        "uncertain_or_vision_without_reason": sum(1 for i in items if i["status"] != "reliable" and not i.get("reasons")),
        "item_page_differs_from_record_page": sum(1 for i in items if i["page_number"] != i["_page"]),
    }
    symbol_status = {}
    for name, char in SYMBOLS.items():
        subset = [i for i in items if char in i["text"]]
        symbol_status[name] = dict(Counter(i["status"] for i in subset)) | {"items": len(subset)}
    structural = [i for i in items if re.search(r"∫|√|∑", i["text"])]
    return {
        "pages": len(pages),
        "page_status": dict(Counter(p["status"] for p in pages)),
        "backends": dict(Counter(p["backend"] for p in pages)),
        "items": len(items),
        "item_status": dict(by_status),
        "item_source": dict(Counter(i["source"] for i in items)),
        "latex_items_total": sum(1 for i in items if i.get("latex")),
        "symbol_status": symbol_status,
        "integral_sqrt_sum_items_reliable": sum(1 for i in structural if i["status"] == "reliable"),
        "integral_sqrt_sum_items": len(structural),
        "violations": violations,
        "vision_validated_items": sum(1 for i in items if i["source"] == "vision"),
        "provenance_complete_items": sum(1 for i in items if i.get("bbox") and i.get("page_number")),
    }


def phase3(blocks, pages_total):
    ids = [b["block_id"] for b in blocks]
    return {
        "blocks": len(blocks),
        "duplicate_block_ids": len(ids) - len(set(ids)),
        "block_types": dict(Counter(b["block_type"] for b in blocks)),
        "blocks_without_pages": sum(1 for b in blocks if not b["pages"]),
        "pages_out_of_range": sum(1 for b in blocks for p in b["pages"] if not 1 <= p <= pages_total),
        "blocks_without_bbox": sum(1 for b in blocks if not b["bboxes"]),
        "block_status": dict(Counter(b["status"] for b in blocks)),
        "related_ids_dangling": sum(1 for b in blocks for r in b["related_block_ids"] if r not in set(ids)),
        "chapters": sorted({b["chapter_number"] for b in blocks if b["chapter_number"] is not None}),
        # The book restarts its chapter numbering per part, so chapter_number alone is NOT a unique
        # chapter key: use (chapter_number, chapter_title) or the page range.
        "chapter_number_to_titles": {
            str(n): sorted({b["chapter_title"] for b in blocks if b["chapter_number"] == n and b["chapter_title"]})
            for n in sorted({b["chapter_number"] for b in blocks if b["chapter_number"] is not None})},
        "blocks_without_chapter": sum(1 for b in blocks if b["chapter_number"] is None),
    }


def phase4(chunks, blocks, pages_total, limit=256):
    by_id = {b["block_id"]: b for b in blocks}
    meta = [c["metadata"] for c in chunks]
    mismatches = Counter()
    for c in chunks:
        m = c["metadata"]
        block = by_id.get(m["block_id"])
        if block is None:
            mismatches["block_id_unknown"] += 1
            continue
        if block["block_type"] != m["block_type"]:
            mismatches["block_type_differs"] += 1
        if (block["chapter_number"] if block["chapter_number"] is not None else -1) != m["chapter_number"]:
            mismatches["chapter_differs"] += 1
        pages = [int(p) for p in m["pages"].split(",")]
        if m["page_number"] not in pages:
            mismatches["page_number_not_in_block_pages"] += 1
        if not 1 <= m["page_number"] <= pages_total:
            mismatches["page_out_of_range"] += 1
        if m["pieces"] > limit:
            mismatches["recorded_pieces_over_limit"] += 1
        if m["chunk_profile"] != "math":
            mismatches["profile_not_math"] += 1
        header = re.search(r"\(pp?\. (\d+)(?:-(\d+))?\)\s*$", c["text"].split("\n", 1)[0])
        if header is None:
            mismatches["no_page_reference_in_header"] += 1
        else:
            low, high = int(header.group(1)), int(header.group(2) or header.group(1))
            if not low <= m["page_number"] <= high and m["page_number"] not in pages:
                mismatches["header_pages_inconsistent"] += 1
    pieces = sorted(m["pieces"] for m in meta)
    return {
        "chunks": len(chunks),
        "pieces_min_median_max": [pieces[0], pieces[len(pieces) // 2], pieces[-1]],
        "recorded_over_limit": sum(1 for p in pieces if p > limit),
        "split_formula_units": sum(1 for m in meta if m["split_unit"]),
        "chunk_status": dict(Counter(m["chunk_status"] for m in meta)),
        "chapters_covered": sorted({m["chapter_number"] for m in meta if m["chapter_number"] >= 0}),
        "mismatches_with_structure": dict(mismatches),
        "duplicate_chunk_texts": len(chunks) - len({c["text"] for c in chunks}),
        "pages_without_any_chunk": sorted(set(range(1, pages_total + 1)) - {m["page_number"] for m in meta})[:50],
    }


def index_vs_chunks(chunks):
    """Compare the live index with the chunk file using a temporary copy of the Chroma folder."""
    source = ROOT / "data" / "chroma_db"
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "db"
        shutil.copytree(source, copy, ignore=shutil.ignore_patterns("*.sqlite-wal", "*.sqlite-shm",
                                                                     "conversations.sqlite", "learning.sqlite"))
        import chromadb
        collection = chromadb.PersistentClient(str(copy)).get_collection("course_math")
        data = collection.get(include=["documents", "metadatas"])
    indexed = Counter(data["documents"])
    expected = Counter(c["text"] for c in chunks)
    return {
        "indexed_chunks": len(data["documents"]),
        "chunk_file_chunks": len(chunks),
        "texts_identical_multiset": indexed == expected,
        "index_profiles": dict(Counter(m.get("chunk_profile") for m in data["metadatas"])),
        "prefixes": dict(Counter(str(i).split(":")[0] + ":" + str(i).split(":")[1] for i in data["ids"])) if data["ids"] and ":" in str(data["ids"][0]) else "n/a",
    }


def backups():
    backup = ROOT / "data" / "chroma_db_backup_before_math_profile" / "chroma.sqlite3"
    return {"backup_exists": backup.exists(), "backup_sqlite_bytes": backup.stat().st_size if backup.exists() else None,
            "backup_sqlite_sha256": sha(backup) if backup.exists() else None}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", type=Path, default=ROOT / "evals" / "m6_audit" / "phase234_audit.json")
    args = parser.parse_args()
    pages = jl("math_bac_technique_book.native_vision.jsonl")
    blocks = jl("math_bac_technique_book.structure.jsonl")
    chunks = jl("math_bac_technique_book.chunks.jsonl")
    report = {
        "phase2_native_extraction": phase2(pages),
        "phase3_structure": phase3(blocks, len(pages)),
        "phase4_chunks": phase4(chunks, blocks, len(pages)),
        "index_vs_chunk_file": index_vs_chunks(chunks),
        "backup": backups(),
        "artifact_sha256": {n: sha(MATH / n) for n in (
            "math_bac_technique_book.native_vision.jsonl", "math_bac_technique_book.structure.jsonl",
            "math_bac_technique_book.chunks.jsonl")},
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
