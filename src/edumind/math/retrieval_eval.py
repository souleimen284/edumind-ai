"""Small retrieval evaluation for the math course: old index vs new index (Milestone 6).

Compares, with retrieval only (no LLM, no API calls):
  A  old index (default chunking)       + default BM25
  B  new index (math chunking profile)  + default BM25
  C  new index (math chunking profile)  + math BM25 tokenizer
in three modes: hybrid (the production retriever), BM25 only, dense only.

Safety: the production index and the backup are never opened directly. Both are copied to a
temporary directory and the copies are queried. A fingerprint of both source folders is taken
before and after the run and must be identical.

Relevance: a retrieved chunk is a hit when its ``page_number`` is in the question's gold pages
(physical PDF pages). Gold labels live in ``evals/math_retrieval/questions.json`` and are frozen
by a SHA-256 in ``questions.sha256``; the run refuses to start if the file changed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

CUTOFFS = (1, 3, 5, 10)
TOP_K = 10
MODES = ("hybrid", "bm25", "dense")
CATEGORIES = ("definition", "theorem", "formula_lookup", "method", "paraphrase", "probability")
N_PDF_PAGES = 392


# ----------------------------------------------------------------------------- gold labels
def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(Path(path).read_bytes())
    return digest.hexdigest()


def validate_questions(document: dict, n_pages: int = N_PDF_PAGES) -> list[dict]:
    questions = document.get("questions")
    if not isinstance(questions, list) or not questions:
        raise ValueError("questions.json has no questions")
    seen: set[str] = set()
    per_category: Counter = Counter()
    for question in questions:
        qid = question.get("id")
        if not qid or qid in seen:
            raise ValueError(f"missing or duplicate question id: {qid!r}")
        seen.add(qid)
        if question.get("category") not in CATEGORIES:
            raise ValueError(f"{qid}: unknown category {question.get('category')!r}")
        if not str(question.get("question", "")).strip():
            raise ValueError(f"{qid}: empty question")
        gold = question.get("gold_pages")
        if not gold or any(not isinstance(p, int) or not 1 <= p <= n_pages for p in gold):
            raise ValueError(f"{qid}: gold_pages must be pages 1-{n_pages}")
        per_category[question["category"]] += 1
    return questions


def load_frozen_questions(questions_path: Path, hash_path: Path) -> tuple[list[dict], str]:
    actual = file_sha256(questions_path)
    expected = hash_path.read_text(encoding="utf-8").split()[0].strip().lower()
    if actual != expected:
        raise RuntimeError(
            f"Gold labels changed after they were frozen ({actual[:12]} != {expected[:12]}). "
            "Refusing to run: gold must not be edited after the comparison design is frozen."
        )
    document = json.loads(Path(questions_path).read_text(encoding="utf-8"))
    return validate_questions(document), actual


# ------------------------------------------------------------------------ folder safety
def tree_fingerprint(directory: Path) -> str:
    """SHA-256 over every file (relative path + content hash), in sorted order."""
    digest = hashlib.sha256()
    root = Path(directory)
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        digest.update(path.relative_to(root).as_posix().encode("utf-8"))
        digest.update(file_sha256(path).encode("ascii"))
    return digest.hexdigest()


# ---------------------------------------------------------------------------- metrics
def is_hit(page: int, gold: list[int], tolerance: int = 0) -> bool:
    return any(abs(page - g) <= tolerance for g in gold)


def question_metrics(results: list[dict], gold: list[int], relevant_in_corpus: int) -> dict:
    """Metrics for one ranked list. ``results`` items: {page, status, words, pieces}."""
    ranks = [i for i, r in enumerate(results, start=1) if is_hit(r["page"], gold)]
    first = ranks[0] if ranks else None
    metrics: dict = {f"hit@{k}": 1.0 if first is not None and first <= k else 0.0 for k in CUTOFFS}
    metrics["mrr"] = 1.0 / first if first is not None else 0.0
    dcg = sum(1.0 / math.log2(i + 1) for i in ranks if i <= 5)
    ideal_n = min(5, max(1, relevant_in_corpus))
    idcg = sum(1.0 / math.log2(i + 1) for i in range(1, ideal_n + 1))
    metrics["ndcg@5"] = dcg / idcg
    covered = {p for p in gold if any(r["page"] == p for r in results)}
    metrics["page_recall@10"] = len(covered) / len(gold)
    metrics["hit@5_tol1"] = 1.0 if any(is_hit(r["page"], gold, 1) for r in results[:5]) else 0.0
    top5 = results[:5]
    metrics["first_hit_rank"] = first
    metrics["top5_status"] = dict(Counter(r.get("status") or "n/a" for r in top5))
    metrics["top5_words_median"] = statistics.median([r["words"] for r in top5]) if top5 else 0
    pieces = [r["pieces"] for r in top5 if r.get("pieces") is not None]
    metrics["top5_pieces_median"] = statistics.median(pieces) if pieces else None
    return metrics


_MEAN_KEYS = ("hit@1", "hit@3", "hit@5", "hit@10", "mrr", "ndcg@5", "page_recall@10", "hit@5_tol1")


def aggregate(rows: list[dict]) -> dict:
    """Mean metrics over a list of per-question rows (each row has metric keys + latency_ms)."""
    if not rows:
        return {}
    out = {key: sum(r[key] for r in rows) / len(rows) for key in _MEAN_KEYS}
    latencies = sorted(r["latency_ms"] for r in rows)
    out["latency_ms_median"] = statistics.median(latencies)
    out["latency_ms_mean"] = sum(latencies) / len(latencies)
    out["n"] = len(rows)
    status: Counter = Counter()
    for r in rows:
        status.update(r["top5_status"])
    total = sum(status.values())
    out["top5_status_share"] = {k: v / total for k, v in sorted(status.items())} if total else {}
    out["top5_words_median"] = statistics.median([r["top5_words_median"] for r in rows])
    pieces = [r["top5_pieces_median"] for r in rows if r["top5_pieces_median"] is not None]
    out["top5_pieces_median"] = statistics.median(pieces) if pieces else None
    return out


def sign_test_p(wins: int, losses: int) -> float:
    """Two-sided exact sign test p-value (ties ignored)."""
    n = wins + losses
    if n == 0:
        return 1.0
    k = min(wins, losses)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2**n
    return min(1.0, 2 * tail)


def paired(rows_x: list[dict], rows_y: list[dict], key: str) -> dict:
    """Compare configuration Y with X question by question on ``key`` (higher is better)."""
    wins = sum(1 for x, y in zip(rows_x, rows_y) if y[key] > x[key])
    losses = sum(1 for x, y in zip(rows_x, rows_y) if y[key] < x[key])
    ties = len(rows_x) - wins - losses
    return {"better": wins, "worse": losses, "same": ties, "sign_test_p": sign_test_p(wins, losses)}


# ------------------------------------------------------------------------------ run
class _NoEmbeddings:
    """Placeholder for BM25-only runs: dense search must never be called with it."""

    def embed_documents(self, texts):  # pragma: no cover - guard
        raise RuntimeError("embeddings are disabled in --no-model runs")

    embed_query = embed_documents


def _git_head(repo: Path) -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, timeout=20
        ).stdout.strip()
    except Exception:  # noqa: BLE001 - metadata only
        return ""


def _to_rows(retrieved, count_pieces) -> list[dict]:
    rows = []
    for item in retrieved:
        meta = item.metadata or {}
        rows.append(
            {
                "page": int(meta.get("page_number", 0)),
                "status": meta.get("chunk_status"),
                "words": len(item.text.split()),
                "pieces": count_pieces(item.text) if count_pieces else None,
            }
        )
    return rows


def run_evaluation(
    old_dir: Path,
    new_dir: Path,
    questions: list[dict],
    modes: tuple[str, ...],
    course_id: str = "math",
    use_model: bool = True,
    rrf_constant: int = 60,
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2",
    embeddings=None,
    piece_counter=None,
) -> dict:
    from edumind.ingestion.vector_store import ChromaKnowledgeBase
    from edumind.math.textutils import math_tokenize
    from edumind.retrieval.bm25_retriever import BM25Retriever
    from edumind.retrieval.dense_retriever import DenseRetriever
    from edumind.retrieval.hybrid_retriever import HybridRetriever

    if not use_model and set(modes) - {"bm25"}:
        raise ValueError("--no-model supports the bm25 mode only")

    count_pieces = piece_counter
    if embeddings is not None:  # injected (tests)
        pass
    elif not use_model:
        embeddings = _NoEmbeddings()
    else:
        from edumind.ingestion.embeddings import SentenceTransformerEmbeddings
        from edumind.math.chunking import load_piece_counter

        embeddings = SentenceTransformerEmbeddings(embedding_model)
        count_pieces = load_piece_counter(embedding_model)

    fingerprints_before = {"old": tree_fingerprint(old_dir), "new": tree_fingerprint(new_dir)}
    work = Path(tempfile.mkdtemp(prefix="edumind_eval_"))
    try:
        shutil.copytree(old_dir, work / "old")
        shutil.copytree(new_dir, work / "new")
        stores = {
            "old": ChromaKnowledgeBase(work / "old", embeddings),
            "new": ChromaKnowledgeBase(work / "new", embeddings),
        }
        corpus = {name: store.get_documents(course_id) for name, store in stores.items()}
        configs = {
            "A": ("old", {}),
            "B": ("new", {}),
            "C": ("new", {"tokenizer": math_tokenize}),
        }
        details: dict = {}
        for name, (which, bm25_options) in configs.items():
            store = stores[which]
            dense = DenseRetriever(store)
            sparse = BM25Retriever(store, **bm25_options)
            hybrid = HybridRetriever(dense, sparse, rrf_constant)
            retrievers = {"hybrid": hybrid, "bm25": sparse, "dense": dense}
            for mode in modes:
                per_question = []
                for question in questions:
                    started = time.perf_counter()
                    retrieved = retrievers[mode].retrieve(question["question"], course_id, TOP_K)
                    latency_ms = (time.perf_counter() - started) * 1000.0
                    ranked = _to_rows(retrieved, count_pieces)
                    gold = question["gold_pages"]
                    in_corpus = sum(1 for d in corpus[which] if is_hit(int(d.metadata.get("page_number", 0)), gold))
                    metrics = question_metrics(ranked, gold, in_corpus)
                    metrics.update(
                        id=question["id"],
                        category=question["category"],
                        latency_ms=latency_ms,
                        top_pages=[r["page"] for r in ranked],
                        relevant_chunks_in_index=in_corpus,
                    )
                    per_question.append(metrics)
                details[f"{name}/{mode}"] = per_question
    finally:
        shutil.rmtree(work, ignore_errors=True)
    fingerprints_after = {"old": tree_fingerprint(old_dir), "new": tree_fingerprint(new_dir)}

    summary: dict = {}
    for key, rows in details.items():
        entry = {"overall": aggregate(rows), "by_category": {}}
        for category in CATEGORIES:
            subset = [r for r in rows if r["category"] == category]
            if subset:
                entry["by_category"][category] = aggregate(subset)
        summary[key] = entry
    comparisons: dict = {}
    for mode in modes:
        for label, x, y in (("B_vs_A", "A", "B"), ("C_vs_B", "B", "C"), ("C_vs_A", "A", "C")):
            comparisons[f"{label}/{mode}"] = {
                metric: paired(details[f"{x}/{mode}"], details[f"{y}/{mode}"], metric) for metric in ("hit@5", "mrr")
            }
    return {
        "index_chunks": {name: len(docs) for name, docs in corpus.items()},
        "fingerprints_before": fingerprints_before,
        "fingerprints_after": fingerprints_after,
        "sources_unchanged": fingerprints_before == fingerprints_after,
        "summary": summary,
        "comparisons": comparisons,
        "details": details,
        "rrf_constant": rrf_constant,
        "modes": list(modes),
        "model_used": use_model,
    }


# --------------------------------------------------------------------------- report
def _pct(value: float) -> str:
    return f"{100 * value:.0f}%"


def render_report(result: dict, meta: dict) -> str:
    modes = result["modes"]
    summary = result["summary"]
    lines = [
        "# Math retrieval evaluation: old index vs new index",
        "",
        f"Run: {meta['timestamp']} - code commit `{meta.get('commit', '')[:10]}` - gold SHA-256 `{meta['gold_sha256'][:16]}` "
        f"- {meta['n_questions']} questions - top {TOP_K} chunks per query - retrieval only, no LLM/API calls.",
        f"Index sizes (chunks): old {result['index_chunks']['old']}, new {result['index_chunks']['new']}. "
        f"Production index and backup unchanged by the run: **{result['sources_unchanged']}**.",
        "",
        "A = old index + default BM25; B = new index + default BM25; C = new index + math BM25 tokenizer. "
        "A hit means a retrieved chunk's page is one of the question's gold pages.",
        "",
    ]
    for mode in modes:
        lines += [f"## Overall - {mode}", "", "| Config | Hit@1 | Hit@3 | Hit@5 | Hit@10 | MRR | nDCG@5 | Page recall@10 | Hit@5 (+-1 page) | Latency median (ms) |", "|---|---|---|---|---|---|---|---|---|---|"]
        for name in ("A", "B", "C"):
            o = summary[f"{name}/{mode}"]["overall"]
            lines.append(
                f"| {name} | {_pct(o['hit@1'])} | {_pct(o['hit@3'])} | {_pct(o['hit@5'])} | {_pct(o['hit@10'])} | "
                f"{o['mrr']:.3f} | {o['ndcg@5']:.3f} | {_pct(o['page_recall@10'])} | {_pct(o['hit@5_tol1'])} | {o['latency_ms_median']:.0f} |"
            )
        lines.append("")
    for mode in modes:
        lines += [f"## By question category - {mode} (Hit@5 / MRR)", "", "| Category | n | A | B | C |", "|---|---|---|---|---|"]
        for category in CATEGORIES:
            cells = []
            n = 0
            for name in ("A", "B", "C"):
                entry = summary[f"{name}/{mode}"]["by_category"].get(category)
                if entry:
                    n = entry["n"]
                    cells.append(f"{_pct(entry['hit@5'])} / {entry['mrr']:.2f}")
                else:
                    cells.append("-")
            lines.append(f"| {category} | {n} | {cells[0]} | {cells[1]} | {cells[2]} |")
        lines.append("")
    lines += ["## Paired comparison (question by question)", "", "| Comparison | Metric | better | worse | same | sign test p |", "|---|---|---|---|---|---|"]
    for key, value in result["comparisons"].items():
        for metric, cmp in value.items():
            lines.append(f"| {key} | {metric} | {cmp['better']} | {cmp['worse']} | {cmp['same']} | {cmp['sign_test_p']:.3f} |")
    lines += ["", "## What the top-5 chunks look like", "", "| Config / mode | Median words | Median word pieces | Chunk status mix in top 5 |", "|---|---|---|---|"]
    for key, value in summary.items():
        o = value["overall"]
        mix = ", ".join(f"{k} {_pct(v)}" for k, v in o["top5_status_share"].items())
        pieces = "n/a" if o["top5_pieces_median"] is None else f"{o['top5_pieces_median']:.0f}"
        lines.append(f"| {key} | {o['top5_words_median']:.0f} | {pieces} | {mix} |")
    for mode in modes:
        lines += ["", f"## Questions with no hit in the top 10 ({mode})", ""]
        for name in ("A", "B", "C"):
            missed = [r["id"] for r in result["details"][f"{name}/{mode}"] if r["first_hit_rank"] is None]
            lines.append(f"- {name}: {', '.join(missed) if missed else 'none'}")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Old vs new math index retrieval evaluation (no API calls)")
    parser.add_argument("--old", type=Path, default=Path("data/chroma_db_backup_before_math_profile"))
    parser.add_argument("--new", type=Path, default=Path("data/chroma_db"))
    parser.add_argument("--questions", type=Path, default=Path("evals/math_retrieval/questions.json"))
    parser.add_argument("--gold-hash", type=Path, default=Path("evals/math_retrieval/questions.sha256"))
    parser.add_argument("--output-dir", type=Path, default=Path("evals/math_retrieval/results"))
    parser.add_argument("--name", default="run")
    parser.add_argument("--modes", default="hybrid,bm25,dense")
    parser.add_argument("--no-model", action="store_true", help="BM25 only; do not load the embedder/tokenizer")
    args = parser.parse_args(argv)

    try:
        questions, gold_hash = load_frozen_questions(args.questions, args.gold_hash)
    except (RuntimeError, ValueError, OSError) as error:
        print(f"STOP: {error}", file=sys.stderr)
        return 2
    modes = tuple(m.strip() for m in args.modes.split(",") if m.strip())
    if any(m not in MODES for m in modes):
        print(f"STOP: modes must be among {MODES}", file=sys.stderr)
        return 2
    if args.no_model:
        modes = ("bm25",)
    for label, path in (("old", args.old), ("new", args.new)):
        if not (path / "chroma.sqlite3").is_file():
            print(f"STOP: no Chroma index found in {label} folder {path}", file=sys.stderr)
            return 2

    from edumind.config import Settings

    settings = Settings.from_environment()
    result = run_evaluation(
        args.old, args.new, questions, modes, use_model=not args.no_model,
        rrf_constant=settings.rrf_constant, embedding_model=settings.embedding_model,
    )
    meta = {
        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "commit": _git_head(Path(".")),
        "gold_sha256": gold_hash,
        "n_questions": len(questions),
    }
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / f"{args.name}.json").write_text(
        json.dumps({"meta": meta, **result}, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    report = render_report(result, meta)
    (args.output_dir / f"{args.name}.md").write_text(report, encoding="utf-8")
    print(report)
    print(f"Wrote {args.output_dir / (args.name + '.json')} and .md")
    if not result["sources_unchanged"]:
        print("ERROR: a source index folder changed during the run", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
