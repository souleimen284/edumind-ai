"""Sealed-test evaluation of the declared retrieval candidates (Milestone 6).

This module REFUSES to run unless every precondition of the evaluation protocol holds:
  1. `candidates_declared.json` exists, names the baseline and AT MOST TWO candidates, and is
     committed and unmodified in Git (so the declaration provably precedes the run);
  2. the second annotation is complete (`second_annotation/agreement_summary.json` exists);
  3. `test.json` matches `test.sha256`;
  4. this declaration has not already been run (one sealed run per declaration; the log is
     append-only). Changing a candidate after seeing results needs a new declaration, which is
     recorded as a new, visible event.
Nothing here tunes anything: it ranks with the declared configurations, reports, and stops.

Reported (baseline vs each candidate): Hit@1/3/5/10, MRR, nDCG@5, right-chapter retrieval,
duplicate-page share, latency, per-category and per-question results, each both as retrieved
and page-deduplicated; the frozen 24-question benchmark as a separate no-harm check; the post-hoc
V3/V4 analysis, labelled post hoc. The 15-point criterion is a practical adoption rule, not a test.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import subprocess
import time
from pathlib import Path

import numpy as np

from . import dev_diagnostics as dd
from .retrieval_eval import sign_test_p

ADOPTION_HIT5_GAIN = 0.15


class SealedEvaluationBlocked(RuntimeError):
    """A protocol precondition is not met; the sealed set was not read."""


def file_sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def git_committed_and_clean(path: Path) -> bool:
    root = path.resolve().parent
    tracked = subprocess.run(["git", "ls-files", "--error-unmatch", path.name], cwd=root,
                             capture_output=True, text=True).returncode == 0
    clean = subprocess.run(["git", "status", "--porcelain", "--", path.name], cwd=root,
                           capture_output=True, text=True).stdout.strip() == ""
    return tracked and clean


def load_declaration(path: Path) -> dict:
    declaration = json.loads(Path(path).read_text(encoding="utf-8"))
    candidates = declaration.get("candidates", [])
    if not 1 <= len(candidates) <= 2:
        raise SealedEvaluationBlocked(f"declare 1 or 2 candidates, found {len(candidates)}")
    if "baseline" not in declaration:
        raise SealedEvaluationBlocked("the declaration must name the baseline configuration")
    return declaration


def check_preconditions(paths: dict, committed=git_committed_and_clean) -> dict:
    reasons = []
    declaration_path = Path(paths["declaration"])
    declaration = None
    if not declaration_path.exists():
        reasons.append("candidates_declared.json does not exist (declare at most two candidates first)")
    else:
        try:
            declaration = load_declaration(declaration_path)
        except SealedEvaluationBlocked as error:
            reasons.append(str(error))
        if not committed(declaration_path):
            reasons.append("the declaration is not committed and unmodified in Git")
    if not Path(paths["agreement"]).exists():
        reasons.append("second annotation is not complete (no agreement_summary.json)")
    if declaration is not None and Path(paths["log"]).exists():
        digest = file_sha256(declaration_path)
        for line in Path(paths["log"]).read_text(encoding="utf-8").splitlines():
            if line.strip() and json.loads(line).get("declaration_sha256") == digest:
                reasons.append("this declaration was already run on the sealed set (one run per declaration)")
                break
    test = Path(paths["test"])
    if test.name != "test.json":
        reasons.append("the sealed file must be named test.json")
    elif not reasons:  # the sealed file is only even hashed once every other precondition holds
        if file_sha256(test) != (test.parent / "test.sha256").read_text().split()[0]:
            reasons.append("test.json does not match test.sha256")
    if reasons:
        raise SealedEvaluationBlocked("; ".join(reasons))
    return declaration


# ----------------------------------------------------------------------------- metrics
def wilson(successes: float, n: int, z: float = 1.96) -> list[float]:
    if n == 0:
        return [0.0, 0.0]
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return [round(max(0.0, centre - half), 3), round(min(1.0, centre + half), 3)]


def rank_questions(config: dd.Config, questions, chunks, embedders, bm25_cache, dense_cache, gold_key):
    """Rows as retrieved and page-deduplicated for every question."""
    pages = [c["metadata"]["page_number"] for c in chunks]
    bm25 = bm25_cache[(config.bm25_text, config.fold_accents_bm25)]
    matrix = dense_cache[(config.model, config.text)] if config.mode != "bm25" else None
    embedder = embedders[config.model] if config.mode != "bm25" else None
    out = []
    for q in questions:
        gold_pages, gold_chapters = gold_key(q)
        start = time.perf_counter()
        ranked = dd.rank_one(config, q["question"], pages, bm25, matrix, embedder)
        latency = (time.perf_counter() - start) * 1000
        raw = dd.question_row(ranked[:10], pages, gold_pages, gold_chapters)
        dedup = dd.question_row(dd.dedup_pages(ranked, pages)[:10], pages, gold_pages, gold_chapters)
        out.append({"id": q["id"], "group": q.get("style") or q.get("category") or "n/a",
                    "chapter": q.get("chapter"), "raw": raw, "dedup": dedup, "latency_ms": latency})
    return out


def summarize(rows: list[dict], view: str) -> dict:
    agg = dd.aggregate([r[view] for r in rows])
    agg["hit@5_wilson95"] = wilson(sum(r[view]["hit@5"] for r in rows), len(rows))
    agg["latency_ms_median"] = round(float(np.median([r["latency_ms"] for r in rows])), 2)
    agg["n"] = len(rows)
    return agg


def by_group(rows: list[dict], view: str) -> dict:
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault(str(r["group"]), []).append(r)
    return {g: {"n": len(rs), "hit@5": round(sum(x[view]["hit@5"] for x in rs) / len(rs), 3),
                "mrr": round(sum(x[view]["mrr"] for x in rs) / len(rs), 3)} for g, rs in sorted(groups.items())}


def paired(base_rows, cand_rows, view="dedup", key="hit@5") -> dict:
    wins = sum(c[view][key] > b[view][key] for b, c in zip(base_rows, cand_rows))
    losses = sum(c[view][key] < b[view][key] for b, c in zip(base_rows, cand_rows))
    return {"metric": f"{view} {key}", "candidate_better": int(wins), "candidate_worse": int(losses),
            "sign_test_p_two_sided": round(sign_test_p(int(wins), int(losses)), 4)}


def adoption(base_test, cand_test, base24, cand24) -> dict:
    gain = summarize(cand_test, "dedup")["hit@5"] - summarize(base_test, "dedup")["hit@5"]
    mrr_ok = summarize(cand_test, "dedup")["mrr"] >= summarize(base_test, "dedup")["mrr"]
    worse_categories = {}
    base_cat, cand_cat = by_group(base24, "dedup"), by_group(cand24, "dedup")
    for category, b in base_cat.items():
        lost = round((b["hit@5"] - cand_cat[category]["hit@5"]) * b["n"])
        if lost > 1:
            worse_categories[category] = lost
    return {"hit5_dedup_gain": round(gain, 4), "needed": ADOPTION_HIT5_GAIN,
            "hit5_criterion_met": gain >= ADOPTION_HIT5_GAIN - 1e-9, "mrr_not_lower": bool(mrr_ok),
            "frozen24_categories_worse_by_more_than_one_question": worse_categories,
            "adopt": bool(gain >= ADOPTION_HIT5_GAIN - 1e-9 and mrr_ok and not worse_categories),
            "note": "practical adoption criterion, not statistical proof"}


def posthoc_v3_v4(sensitivity: dict, config_rows24: list[dict], questions24: list[dict], chunks, config, embedders,
                  bm25_cache, dense_cache) -> dict:
    """Post hoc: V3/V4 under the corrected evidence tiers (separate from every other number)."""
    pages = [c["metadata"]["page_number"] for c in chunks]
    bm25 = bm25_cache[(config.bm25_text, config.fold_accents_bm25)]
    matrix = dense_cache[(config.model, config.text)] if config.mode != "bm25" else None
    embedder = embedders[config.model] if config.mode != "bm25" else None
    by_id = {q["id"]: q for q in questions24}
    out = {"label": "POST HOC (tiers decided after the retrieval results were seen)"}
    for entry in sensitivity["questions"]:
        ranked = dd.dedup_pages(dd.rank_one(config, by_id[entry["id"]]["question"], pages, bm25, matrix, embedder), pages)[:10]
        out[entry["id"]] = {name: dd.question_row(ranked, pages, gold, [])["first_hit_rank"]
                            for name, gold in entry["analysis_sets"].items()}
    return out


def append_log(path: Path, record: dict) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def run_sealed(root: Path, embedders: dict, chunks: list[dict], cache_dir: Path | None, committed=git_committed_and_clean,
               head: str = "") -> dict:
    paths = {
        "declaration": root / "evals/m6_diagnostics/candidates_declared.json",
        "agreement": root / "evals/math_paraphrase_v2/second_annotation/agreement_summary.json",
        "test": root / "evals/math_paraphrase_v2/test.json",
        "log": root / "evals/m6_diagnostics/sealed_runs.jsonl",
    }
    declaration = check_preconditions(paths, committed)  # raises before anything sealed is read
    test_questions = json.loads(paths["test"].read_text(encoding="utf-8"))["questions"]
    q24 = json.loads((root / "evals/math_retrieval/questions.json").read_text(encoding="utf-8"))["questions"]
    sensitivity = json.loads((root / "evals/math_retrieval/sensitivity_v3_v4_posthoc.json").read_text(encoding="utf-8"))
    configs = [dd.Config(**declaration["baseline"])] + [dd.Config(**c) for c in declaration["candidates"]]
    text_variants = {(c.model, c.text) for c in configs if c.mode != "bm25"}
    bm25_cache = dd.build_bm25(chunks, {(c.bm25_text, c.fold_accents_bm25) for c in configs})
    dense_cache = {}
    for model, variant in text_variants:
        texts = [dd.TEXT_VARIANTS[variant](c["text"]) for c in chunks]
        dense_cache[(model, variant)], _ = dd.doc_matrix(embedders[model], texts, cache_dir)
    gold_test = lambda q: (q["gold"]["primary_pages"], q["gold"]["gold_chapters"])  # noqa: E731
    gold_24 = lambda q: (q["gold_pages"], [])  # noqa: E731
    results = {}
    for config in configs:
        test_rows = rank_questions(config, test_questions, chunks, embedders, bm25_cache, dense_cache, gold_test)
        rows24 = rank_questions(config, q24, chunks, embedders, bm25_cache, dense_cache, gold_24)
        results[config.name] = {
            "config": config.as_dict(),
            "sealed_test": {view: summarize(test_rows, view) for view in ("raw", "dedup")},
            "sealed_test_by_style": {view: by_group(test_rows, view) for view in ("raw", "dedup")},
            "sealed_test_per_question_first_hit_rank": {
                r["id"]: {"raw": r["raw"]["first_hit_rank"], "dedup": r["dedup"]["first_hit_rank"]} for r in test_rows},
            "frozen24_no_harm": {view: summarize(rows24, view) for view in ("raw", "dedup")},
            "frozen24_by_category": {view: by_group(rows24, view) for view in ("raw", "dedup")},
            "posthoc_v3_v4": posthoc_v3_v4(sensitivity, rows24, q24, chunks, config, embedders, bm25_cache, dense_cache),
            "_test_rows": test_rows, "_rows24": rows24,
        }
    base = results[configs[0].name]
    comparisons = {}
    for config in configs[1:]:
        cand = results[config.name]
        comparisons[config.name] = {
            "paired_sealed_test_hit@5_dedup": paired(base["_test_rows"], cand["_test_rows"]),
            "paired_sealed_test_mrr_is_not_reported_as_sign_test": True,
            "adoption": adoption(base["_test_rows"], cand["_test_rows"], base["_rows24"], cand["_rows24"]),
        }
    for entry in results.values():
        entry.pop("_test_rows"), entry.pop("_rows24")
    report = {
        "protocol": "sealed test, single run per declaration; no tuning on these results",
        "declaration_sha256": file_sha256(paths["declaration"]),
        "test_sha256": file_sha256(paths["test"]), "git_head": head,
        "limitations": ["30 questions: one question = 3.3 points; confidence intervals are wide",
                        "gold labels from one annotator unless agreement_summary.json says otherwise",
                        "questions were drafted after seeing earlier retrieval failures (bias note in README)"],
        "results": results, "comparisons": comparisons,
        "decision": "ADOPT a candidate only if comparisons[...].adoption.adopt is true; otherwise keep the baseline",
    }
    append_log(paths["log"], {"declaration_sha256": report["declaration_sha256"], "git_head": head,
                              "ran_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                              "adopt": {n: c["adoption"]["adopt"] for n, c in comparisons.items()}})
    return report


def main(argv: list[str] | None = None) -> int:
    root = Path(__file__).resolve().parents[3]
    parser = argparse.ArgumentParser(prog="sealed-eval", description=__doc__.splitlines()[0])
    parser.add_argument("--chunks", type=Path, default=root / "data/math/math_bac_technique_book.chunks.jsonl")
    parser.add_argument("--cache", type=Path, default=root / "data/math/diag_cache")
    parser.add_argument("--out", type=Path, default=root / "data/math/diag")
    args = parser.parse_args(argv)
    embedders = {}
    try:
        declaration_path = root / "evals/m6_diagnostics/candidates_declared.json"
        # preconditions are checked before any model is loaded and before the sealed file is hashed
        declaration = check_preconditions({
            "declaration": declaration_path,
            "agreement": root / "evals/math_paraphrase_v2/second_annotation/agreement_summary.json",
            "test": root / "evals/math_paraphrase_v2/test.json",
            "log": root / "evals/m6_diagnostics/sealed_runs.jsonl"})
        models = {"minilm"} | {c.get("model", "minilm") for c in declaration["candidates"]}
        for key in sorted(models):
            name, qp, dp = dd.MODEL_TABLE[key]
            embedders[key] = dd.SentenceTransformerEmbedder(name, qp, dp)
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True).stdout.strip()
        report = run_sealed(root, embedders, dd.load_chunks(args.chunks), args.cache, head=head)
    except SealedEvaluationBlocked as error:
        print(f"BLOCKED: {error}")
        return 3
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"sealed_{time.strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({k: v["adoption"] for k, v in report["comparisons"].items()}, indent=2))
    print(f"Full report: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
