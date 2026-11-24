"""Development-only retrieval diagnostics for the paraphrase problem (Milestone 6).

Hard rules enforced in code:
  * only `dev.json` (10 questions) is read; its SHA-256 must match `dev.sha256`; a path that is
    not named dev.json is refused, so the sealed test file can never be loaded here;
  * nothing in data/chroma_db, the backup, the production config or the retrieval code is
    modified: the experiments rebuild rankings from the exported chunk file (`*.chunks.jsonl`,
    verified identical to the live index by scripts/audit_m6_artifacts.py) in memory, with
    embeddings cached under data/math/diag_cache/;
  * single-factor experiments first, then a small list of combinations declared up front.

Results are diagnosis, not selection: with 10 questions no configuration is chosen from them
alone (see the report's conclusion and the sealed-test protocol in the dataset README).
"""

from __future__ import annotations

import argparse
import bisect
import hashlib
import json
import math
import re
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Protocol

import numpy as np

CUTOFFS = (1, 3, 5, 10)
# Physical start page of each of the 16 chapters (+ end sentinel), same table as the v2 dataset tests.
CHAPTER_STARTS = [7, 35, 59, 78, 99, 117, 143, 167, 193, 221, 241, 257, 275, 307, 331, 366, 393]
_LETTERS = "a-zàâäçéèêëîïôöûùüÿœ"
_HYPHEN_BREAK = re.compile(rf"(?<=[{_LETTERS}])-\s+(?=[{_LETTERS}])")


def chapter_of(page: int) -> int | None:
    index = bisect.bisect_right(CHAPTER_STARTS, page) - 1
    return index + 1 if 0 <= index < 16 else None


# ---------------------------------------------------------------- data loading (dev only)
def load_dev_questions(path: Path) -> list[dict]:
    path = Path(path)
    if path.name != "dev.json":
        raise ValueError("only dev.json may be used for diagnostics (the sealed test file is refused)")
    expected = (path.parent / "dev.sha256").read_text().split()[0]
    actual = hashlib.sha256(path.read_bytes()).hexdigest()
    if expected != actual:
        raise ValueError("dev.json does not match dev.sha256: the frozen dataset was modified")
    questions = json.loads(path.read_text(encoding="utf-8"))["questions"]
    if len(questions) != 10:
        raise ValueError(f"expected 10 dev questions, found {len(questions)}")
    return questions


def load_chunks(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle]


# ---------------------------------------------------------------- text variants
def strip_header(text: str) -> str:
    return text.split("\n", 1)[1] if "\n" in text else text


def repair_hyphenation(text: str) -> str:
    """'dériv- able' -> 'dérivable'. Only a hyphen followed by whitespace is a line-break artefact;
    'peut-être' and 'est-ce' have no space after the hyphen and are left alone."""
    return _HYPHEN_BREAK.sub("", text)


def fold_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn")


def tokenize(text: str, fold: bool = False) -> list[str]:
    text = fold_accents(text.lower()) if fold else text.lower()
    return re.findall(r"\w+", text, flags=re.UNICODE)


TEXT_VARIANTS: dict[str, Callable[[str], str]] = {
    "as_indexed": lambda t: t,
    "no_header": strip_header,
    "hyphen_repaired": repair_hyphenation,
    "no_header_hyphen_repaired": lambda t: repair_hyphenation(strip_header(t)),
}


# ---------------------------------------------------------------- embedders
class Embedder(Protocol):
    name: str
    def encode(self, texts: list[str], is_query: bool) -> np.ndarray: ...


@dataclass
class SentenceTransformerEmbedder:
    model_name: str
    query_prefix: str = ""
    doc_prefix: str = ""
    batch_size: int = 32
    name: str = field(init=False)

    def __post_init__(self):
        from sentence_transformers import SentenceTransformer
        self.name = self.model_name
        self._model = SentenceTransformer(self.model_name)

    @property
    def max_seq_length(self) -> int:
        return int(self._model.max_seq_length)

    def encode(self, texts: list[str], is_query: bool) -> np.ndarray:
        prefix = self.query_prefix if is_query else self.doc_prefix
        vectors = self._model.encode([prefix + t for t in texts], normalize_embeddings=True,
                                     batch_size=self.batch_size, show_progress_bar=False)
        return np.asarray(vectors, dtype=np.float32)


def doc_matrix(embedder: Embedder, texts: list[str], cache_dir: Path | None) -> tuple[np.ndarray, float]:
    """Embeddings of all documents, cached on disk. Returns (matrix, seconds spent encoding)."""
    key = hashlib.sha256((embedder.name + "\x00" + "\x00".join(texts)).encode()).hexdigest()[:24]
    cache = cache_dir / f"{key}.npy" if cache_dir else None
    if cache and cache.exists():
        return np.load(cache), 0.0
    start = time.perf_counter()
    matrix = embedder.encode(texts, is_query=False)
    seconds = time.perf_counter() - start
    if cache:
        cache_dir.mkdir(parents=True, exist_ok=True)
        np.save(cache, matrix)
    return matrix, seconds


# ---------------------------------------------------------------- rankings and fusion
def bm25_ranking(question: str, bm25, fold: bool, top: int) -> list[int]:
    scores = bm25.get_scores(tokenize(question, fold))
    order = sorted(range(len(scores)), key=lambda i: (-scores[i], i))
    return order[:top]


def dense_ranking(query_vector: np.ndarray, matrix: np.ndarray, top: int) -> list[int]:
    scores = matrix @ query_vector
    order = np.lexsort((np.arange(len(scores)), -scores))
    return [int(i) for i in order[:top]]


def rrf(lists: list[list[int]], constant: int) -> list[int]:
    scores: dict[int, float] = {}
    for ranked in lists:
        for rank, index in enumerate(ranked, start=1):
            scores[index] = scores.get(index, 0.0) + 1.0 / (constant + rank)
    return sorted(scores, key=lambda i: (-scores[i], i))


def dedup_pages(ranked: list[int], pages: list[int]) -> list[int]:
    seen, out = set(), []
    for index in ranked:
        if pages[index] not in seen:
            seen.add(pages[index])
            out.append(index)
    return out


# ---------------------------------------------------------------- metrics
def question_row(ranked: list[int], pages: list[int], gold_pages: list[int], gold_chapters: list[int]) -> dict:
    ranked_pages = [pages[i] for i in ranked]
    ranks = [r for r, p in enumerate(ranked_pages, start=1) if p in gold_pages]
    first = ranks[0] if ranks else None
    row = {f"hit@{k}": 1.0 if first is not None and first <= k else 0.0 for k in CUTOFFS}
    row["mrr"] = 1.0 / first if first else 0.0
    dcg = sum(1.0 / math.log2(r + 1) for r in ranks if r <= 5)
    ideal = sum(1.0 / math.log2(i + 1) for i in range(1, min(5, len(gold_pages)) + 1))
    row["ndcg@5"] = dcg / ideal if ideal else 0.0
    chapters = [chapter_of(p) for p in ranked_pages[:5]]
    row["chapter_hit@5"] = 1.0 if any(c in gold_chapters for c in chapters) else 0.0
    top5 = ranked_pages[:5]
    row["dup_page_share@5"] = 1 - len(set(top5)) / len(top5) if top5 else 0.0
    row["first_hit_rank"] = first
    return row


def aggregate(rows: list[dict]) -> dict:
    keys = [f"hit@{k}" for k in CUTOFFS] + ["mrr", "ndcg@5", "chapter_hit@5", "dup_page_share@5"]
    return {k: round(sum(r[k] for r in rows) / len(rows), 4) for k in keys}


# ---------------------------------------------------------------- the experiment grid
@dataclass(frozen=True)
class Config:
    name: str
    factor: str            # which hypothesis (H1..H6) this isolates
    model: str = "minilm"  # key into the embedder table
    text: str = "as_indexed"
    bm25_text: str = "as_indexed"
    fold_accents_bm25: bool = False
    pool: int = 10
    rrf_k: int = 60
    dedup: str = "none"    # none | post | pre
    mode: str = "hybrid"   # hybrid | dense | bm25

    def as_dict(self) -> dict:
        return self.__dict__.copy()


def experiment_grid(alt_models: list[str]) -> list[Config]:
    grid = [Config("B0_baseline", "baseline")]
    grid += [Config(f"H1_pool{p}", "H1 candidate pool", pool=p) for p in (30, 50, 100)]
    grid += [Config(f"H1_rrf{k}_pool30", "H1/H2 fusion constant", pool=30, rrf_k=k) for k in (10, 30, 100)]
    grid += [Config("H2_dense_only", "H2 complementarity", mode="dense"),
             Config("H2_bm25_only", "H2 complementarity", mode="bm25")]
    grid += [Config("H3_no_header_dense", "H3 header influence", text="no_header"),
             Config("H3_no_header_both", "H3 header influence", text="no_header", bm25_text="no_header")]
    grid += [Config("H4_dedup_post", "H4 duplicate pages", dedup="post"),
             Config("H4_dedup_pre_pool30", "H4 duplicate pages", dedup="pre", pool=30)]
    grid += [Config("H5_hyphen_repaired", "H5 hyphenation", text="hyphen_repaired", bm25_text="hyphen_repaired"),
             Config("H5_accent_folded_bm25", "H5 normalisation", fold_accents_bm25=True)]
    for model in alt_models:
        grid += [Config(f"H6_{model}_dense", "H6 embedder", model=model, mode="dense"),
                 Config(f"H6_{model}_hybrid", "H6 embedder", model=model)]
    # Combinations declared BEFORE looking at any result (no post-hoc combinations).
    grid += [Config("C1_pool30_dedup", "combo", pool=30, dedup="post"),
             Config("C2_pool30_dedup_noheader", "combo", pool=30, dedup="post", text="no_header",
                    bm25_text="no_header")]
    for model in alt_models:
        grid.append(Config(f"C3_{model}_pool30_dedup", "combo", model=model, pool=30, dedup="post"))
    return grid


def _top_pool(config: Config) -> int:
    return max(config.pool, 10)


def rank_one(config: Config, question: str, pages: list[int], bm25, matrix, embedder) -> list[int]:
    """Ranked chunk indices for one question under one configuration (no truncation to 10)."""
    lists = []
    pool = _top_pool(config)
    if config.mode in ("hybrid", "dense"):
        vector = embedder.encode([question], is_query=True)[0]
        if config.dedup == "pre":
            dense = dedup_pages(dense_ranking(vector, matrix, len(pages)), pages)[:config.pool]
        else:
            dense = dense_ranking(vector, matrix, pool if config.mode == "hybrid" else 10)
        lists.append(dense[:config.pool] if config.mode == "hybrid" else dense)
    if config.mode in ("hybrid", "bm25"):
        sparse = bm25_ranking(question, bm25, config.fold_accents_bm25,
                              len(pages) if config.dedup == "pre" else pool)
        if config.dedup == "pre":
            sparse = dedup_pages(sparse, pages)[:config.pool]
        lists.append(sparse[:config.pool] if config.mode == "hybrid" else sparse[:10])
    ranked = rrf(lists, config.rrf_k) if len(lists) > 1 else lists[0]
    if config.dedup == "post":
        ranked = dedup_pages(ranked, pages)
    return ranked


def run_config(config, questions, chunks, embedders, bm25_cache, dense_cache, repeat_latency: int = 1):
    """Rank every dev question under one configuration. Returns per-question rows + latency."""
    pages = [c["metadata"]["page_number"] for c in chunks]
    rows, latencies = [], []
    bm25 = bm25_cache[(config.bm25_text, config.fold_accents_bm25)]
    matrix = dense_cache[(config.model, config.text)] if config.mode != "bm25" else None
    embedder = embedders[config.model] if config.mode != "bm25" else None
    for q in questions:
        gold = q["gold"]
        start = time.perf_counter()
        for _ in range(repeat_latency):
            ranked = rank_one(config, q["question"], pages, bm25, matrix, embedder)[:10]
        latencies.append((time.perf_counter() - start) * 1000 / repeat_latency)
        row = question_row(ranked, pages, gold["primary_pages"], gold["gold_chapters"])
        row["id"] = q["id"]
        rows.append(row)
    return rows, latencies


def build_bm25(chunks: list[dict], variants: set[tuple[str, bool]]):
    from rank_bm25 import BM25Okapi
    out = {}
    for text_variant, fold in variants:
        transform = TEXT_VARIANTS[text_variant]
        out[(text_variant, fold)] = BM25Okapi([tokenize(transform(c["text"]), fold) for c in chunks])
    return out


# ---------------------------------------------------------------- French synonym probe (H6)
SYNONYM_PROBE = [
    ("fonction inverse", "fonction réciproque"),
    ("une fonction qui ne fait que monter", "fonction strictement croissante"),
    ("changement de concavité", "point d'inflexion"),
    ("écart entre deux valeurs de la fonction", "inégalité des accroissements finis"),
    ("temps d'attente avant une panne", "loi exponentielle"),
    ("distance à l'origine d'un complexe", "module d'un nombre complexe"),
    ("événements sans influence l'un sur l'autre", "événements indépendants"),
    ("fonction égale à sa dérivée", "fonction exponentielle"),
]
CONTROL_PROBE = [
    ("fonction inverse", "loi binomiale"),
    ("changement de concavité", "produit vectoriel"),
    ("temps d'attente avant une panne", "suite arithmétique"),
    ("module d'un nombre complexe", "inégalité des accroissements finis"),
]


def synonym_probe(embedder: Embedder) -> dict:
    def sims(pairs):
        a = embedder.encode([p[0] for p in pairs], is_query=True)
        b = embedder.encode([p[1] for p in pairs], is_query=False)
        return [float(x @ y) for x, y in zip(a, b)]
    related, control = sims(SYNONYM_PROBE), sims(CONTROL_PROBE)
    return {"related_mean_cosine": round(float(np.mean(related)), 4),
            "control_mean_cosine": round(float(np.mean(control)), 4),
            "separation": round(float(np.mean(related) - np.mean(control)), 4),
            "related_above_all_controls": sum(1 for r in related if r > max(control)),
            "n_related": len(related)}


# ---------------------------------------------------------------- orchestration
def run_diagnostics(questions, chunks, embedders: dict, cache_dir: Path | None, alt_models: list[str],
                    repeats: int = 2) -> dict:
    grid = experiment_grid(alt_models)
    text_variants = {(c.model, c.text) for c in grid if c.mode != "bm25"}
    bm25_variants = {(c.bm25_text, c.fold_accents_bm25) for c in grid}
    bm25_cache = build_bm25(chunks, bm25_variants)
    dense_cache, encode_seconds = {}, {}
    for model, variant in sorted(text_variants):
        texts = [TEXT_VARIANTS[variant](c["text"]) for c in chunks]
        dense_cache[(model, variant)], seconds = doc_matrix(embedders[model], texts, cache_dir)
        encode_seconds[f"{model}/{variant}"] = round(seconds, 1)
    results, baseline_rows = [], None
    for config in grid:
        runs = [run_config(config, questions, chunks, embedders, bm25_cache, dense_cache)
                for _ in range(repeats)]
        rows, latencies = runs[0]
        deterministic = all([r["first_hit_rank"] for r in run[0]] == [r["first_hit_rank"] for r in rows]
                            for run in runs)
        if config.name == "B0_baseline":
            baseline_rows = rows
        metrics = aggregate(rows)
        entry = {
            "config": config.as_dict(), "metrics": metrics,
            "per_question_first_hit_rank": {r["id"]: r["first_hit_rank"] for r in rows},
            "latency_ms_median_per_query": round(float(np.median(latencies)), 2),
            "deterministic_across_runs": deterministic,
        }
        results.append(entry)
    base = next(e for e in results if e["config"]["name"] == "B0_baseline")
    for entry in results:
        entry["delta_vs_baseline"] = {k: round(entry["metrics"][k] - base["metrics"][k], 4)
                                      for k in entry["metrics"]}
        wins = losses = 0
        for qid, rank in entry["per_question_first_hit_rank"].items():
            base_rank = base["per_question_first_hit_rank"][qid]
            b = base_rank if base_rank else 10**6
            r = rank if rank else 10**6
            wins += r < b
            losses += r > b
        entry["questions_improved"], entry["questions_worse"] = int(wins), int(losses)
    return {
        "dataset": "evals/math_paraphrase_v2/dev.json (10 questions, SHA-256 verified)",
        "n_chunks": len(chunks),
        "embedding_seconds": encode_seconds,
        "experiments": results,
        "probe": {name: synonym_probe(e) for name, e in embedders.items()},
    }


def render_markdown(report: dict) -> str:
    lines = ["| config | factor | hit@1 | hit@5 | hit@10 | MRR | nDCG@5 | chapter@5 | dup@5 | better/worse | ms/q |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for e in report["experiments"]:
        m = e["metrics"]
        lines.append(f"| {e['config']['name']} | {e['config']['factor']} | {m['hit@1']:.2f} | {m['hit@5']:.2f} | "
                     f"{m['hit@10']:.2f} | {m['mrr']:.3f} | {m['ndcg@5']:.3f} | {m['chapter_hit@5']:.2f} | "
                     f"{m['dup_page_share@5']:.2f} | {e['questions_improved']}/{e['questions_worse']} | "
                     f"{e['latency_ms_median_per_query']} |")
    return "\n".join(lines)


MODEL_TABLE = {
    "minilm": ("sentence-transformers/all-MiniLM-L6-v2", "", ""),
    "multi_minilm": ("sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2", "", ""),
    "e5_small": ("intfloat/multilingual-e5-small", "query: ", "passage: "),
}


def main(argv: list[str] | None = None) -> int:
    root = Path(__file__).resolve().parents[3]
    parser = argparse.ArgumentParser(prog="dev-diagnostics", description=__doc__.splitlines()[0])
    parser.add_argument("--dev", type=Path, default=root / "evals/math_paraphrase_v2/dev.json")
    parser.add_argument("--chunks", type=Path, default=root / "data/math/math_bac_technique_book.chunks.jsonl")
    parser.add_argument("--cache", type=Path, default=root / "data/math/diag_cache")
    parser.add_argument("--out", type=Path, default=root / "data/math/diag")
    parser.add_argument("--models", nargs="*", default=["multi_minilm", "e5_small"],
                        help="alternative embedders to compare (keys of MODEL_TABLE)")
    args = parser.parse_args(argv)
    questions = load_dev_questions(args.dev)
    chunks = load_chunks(args.chunks)
    embedders = {}
    for key in ["minilm", *args.models]:
        name, qp, dp = MODEL_TABLE[key]
        embedders[key] = SentenceTransformerEmbedder(name, qp, dp)
    report = run_diagnostics(questions, chunks, embedders, args.cache, list(args.models))
    report["alt_models_max_seq_length"] = {k: getattr(e, "max_seq_length", None) for k, e in embedders.items()}
    args.out.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    (args.out / f"dev_diagnostics_{stamp}.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    table = render_markdown(report)
    (args.out / f"dev_diagnostics_{stamp}.md").write_text(table + "\n", encoding="utf-8")
    print(table)
    print(json.dumps(report["probe"], indent=2))
    print(f"\nWritten to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
