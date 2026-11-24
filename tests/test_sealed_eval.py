"""The sealed evaluation refuses to run unless the protocol preconditions hold."""

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from edumind.math import dev_diagnostics as dd
from edumind.math import sealed_eval as se
from tests.test_dev_diagnostics import BagEmbedder, synthetic_chunks

ROOT = Path(__file__).resolve().parents[1]
BASELINE = dd.Config("B0_baseline", "baseline").as_dict()
CAND = dd.Config("C1_pool30_dedup", "combo", pool=30, dedup="post").as_dict()


def make_root(tmp_path, with_agreement=True, candidates=(CAND,), with_declaration=True):
    root = tmp_path / "repo"
    (root / "evals/m6_diagnostics").mkdir(parents=True)
    (root / "evals/math_paraphrase_v2/second_annotation").mkdir(parents=True)
    (root / "evals/math_retrieval").mkdir(parents=True)
    for name in ("questions.json", "sensitivity_v3_v4_posthoc.json"):
        shutil.copy(ROOT / "evals/math_retrieval" / name, root / "evals/math_retrieval" / name)
    # SYNTHETIC sealed file (never the real one) with its own hash
    test = {"questions": [
        {"id": f"T{i}", "style": "SS" if i % 2 else "C", "chapter": 1, "question": q,
         "gold": {"primary_pages": [p], "gold_chapters": [1]}}
        for i, (q, p) in enumerate([("dérivée tangente", 10), ("module complexe", 22), ("primitive intégrale", 16)])]}
    text = json.dumps(test)
    (root / "evals/math_paraphrase_v2/test.json").write_text(text, encoding="utf-8")
    (root / "evals/math_paraphrase_v2/test.sha256").write_text(hashlib.sha256(text.encode()).hexdigest() + "  test.json\n")
    if with_agreement:
        (root / "evals/math_paraphrase_v2/second_annotation/agreement_summary.json").write_text("{}")
    if with_declaration:
        (root / "evals/m6_diagnostics/candidates_declared.json").write_text(
            json.dumps({"baseline": BASELINE, "candidates": list(candidates)}))
    return root


def run(root, committed=lambda p: True):
    return se.run_sealed(root, {"minilm": BagEmbedder()}, synthetic_chunks(), None, committed, head="abc")


def test_blocked_without_declaration(tmp_path):
    root = make_root(tmp_path, with_declaration=False)
    with pytest.raises(se.SealedEvaluationBlocked, match="does not exist"):
        run(root)


def test_blocked_without_second_annotation(tmp_path):
    with pytest.raises(se.SealedEvaluationBlocked, match="second annotation"):
        run(make_root(tmp_path, with_agreement=False))


def test_blocked_when_declaration_is_not_committed(tmp_path):
    with pytest.raises(se.SealedEvaluationBlocked, match="not committed"):
        run(make_root(tmp_path), committed=lambda p: False)


def test_more_than_two_candidates_is_refused(tmp_path):
    root = make_root(tmp_path, candidates=(CAND, CAND, CAND))
    with pytest.raises(se.SealedEvaluationBlocked, match="1 or 2 candidates"):
        run(root)


def test_sealed_file_is_not_hashed_or_read_when_a_precondition_fails(tmp_path, monkeypatch):
    root = make_root(tmp_path, with_agreement=False)
    touched = []
    original = se.file_sha256
    monkeypatch.setattr(se, "file_sha256", lambda p: touched.append(Path(p).name) or original(p))
    with pytest.raises(se.SealedEvaluationBlocked):
        run(root)
    assert "test.json" not in touched


def test_tampered_sealed_file_is_refused(tmp_path):
    root = make_root(tmp_path)
    (root / "evals/math_paraphrase_v2/test.json").write_text('{"questions": []}')
    with pytest.raises(se.SealedEvaluationBlocked, match="test.sha256"):
        run(root)


def test_successful_run_reports_everything_and_is_single_use(tmp_path):
    root = make_root(tmp_path)
    report = run(root)
    assert set(report["results"]) == {"B0_baseline", "C1_pool30_dedup"}
    base = report["results"]["B0_baseline"]
    assert set(base["sealed_test"]) == {"raw", "dedup"}
    assert {"hit@1", "hit@3", "hit@5", "hit@10", "mrr", "ndcg@5", "chapter_hit@5", "dup_page_share@5",
            "latency_ms_median", "hit@5_wilson95"} <= set(base["sealed_test"]["dedup"])
    assert set(base["sealed_test_by_style"]["dedup"]) == {"C", "SS"}
    assert len(base["sealed_test_per_question_first_hit_rank"]) == 3
    assert set(base["frozen24_by_category"]["dedup"]) >= {"definition", "paraphrase", "probability"}
    assert base["posthoc_v3_v4"]["label"].startswith("POST HOC")
    assert set(base["posthoc_v3_v4"]["V4"]) == {"original", "core_only", "core_plus_supporting",
                                               "core_plus_supporting_plus_alternative_method"}
    adoption = report["comparisons"]["C1_pool30_dedup"]["adoption"]
    assert adoption["needed"] == 0.15 and "practical adoption criterion" in adoption["note"]
    assert "limitations" in report
    log = (root / "evals/m6_diagnostics/sealed_runs.jsonl").read_text().splitlines()
    assert len(log) == 1
    with pytest.raises(se.SealedEvaluationBlocked, match="already run"):
        run(root)


def test_adoption_rule():
    def rows(hit5, mrr=0.5):
        return [{"id": str(i), "group": "g", "latency_ms": 1.0,
                 "dedup": {"hit@1": 0, "hit@3": 0, "hit@5": h, "hit@10": h, "mrr": mrr, "ndcg@5": 0,
                           "chapter_hit@5": 0, "dup_page_share@5": 0, "first_hit_rank": None}}
                for i, h in enumerate(hit5)]
    base = rows([0, 0, 0, 0, 1, 1, 1, 1, 0, 0])
    good = rows([1, 1, 0, 0, 1, 1, 1, 1, 0, 0])      # +20 points
    assert se.adoption(base, good, base, base)["adopt"] is True
    small = rows([1, 0, 0, 0, 1, 1, 1, 1, 0, 0])     # +10 points
    assert se.adoption(base, small, base, base)["hit5_criterion_met"] is False
    worse24 = rows([0, 0, 0, 0, 0, 0, 1, 1, 0, 0])   # two questions lost in one category
    assert se.adoption(base, good, base, worse24)["adopt"] is False
    assert se.adoption(base, rows([1, 1, 0, 0, 1, 1, 1, 1, 0, 0], mrr=0.4), base, base)["mrr_not_lower"] is False
