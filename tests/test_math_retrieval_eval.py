import json
import math
from pathlib import Path

import pytest
from langchain_core.documents import Document

from edumind.ingestion.vector_store import ChromaKnowledgeBase
from edumind.math import retrieval_eval as ev

ROOT = Path(__file__).resolve().parent.parent
QUESTIONS = ROOT / "evals" / "math_retrieval" / "questions.json"
HASH = ROOT / "evals" / "math_retrieval" / "questions.sha256"


class FakeEmbeddings:
    """Deterministic 16-d bag-of-characters vectors; no model download."""

    def _vec(self, text):
        v = [0.0] * 16
        for ch in text.lower():
            v[ord(ch) % 16] += 1.0
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / norm for x in v]

    def embed_documents(self, texts):
        return [self._vec(t) for t in texts]

    def embed_query(self, text):
        return self._vec(text)


def result(page, status=None, words=10):
    return {"page": page, "status": status, "words": words, "pieces": None}


# ---------------------------------------------------------------- frozen gold labels
def test_frozen_questions_are_valid_and_balanced():
    questions, digest = ev.load_frozen_questions(QUESTIONS, HASH)
    assert len(questions) == 24
    for category in ev.CATEGORIES:
        assert sum(1 for q in questions if q["category"] == category) == 4
    assert len(digest) == 64


def test_changed_gold_is_refused(tmp_path):
    copy = tmp_path / "questions.json"
    data = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    data["questions"][0]["gold_pages"] = [200]
    copy.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(RuntimeError, match="frozen"):
        ev.load_frozen_questions(copy, HASH)


def test_validation_rejects_bad_labels():
    base = {"id": "X1", "category": "definition", "question": "q?", "gold_pages": [10]}
    ev.validate_questions({"questions": [base]})
    for change in ({"gold_pages": [0]}, {"gold_pages": [393]}, {"gold_pages": []}, {"category": "other"}, {"question": " "}):
        with pytest.raises(ValueError):
            ev.validate_questions({"questions": [{**base, **change}]})
    with pytest.raises(ValueError):
        ev.validate_questions({"questions": [base, base]})


# ---------------------------------------------------------------------------- metrics
def test_hit_and_rank_metrics():
    m = ev.question_metrics([result(5), result(9), result(12)], [9], relevant_in_corpus=1)
    assert (m["hit@1"], m["hit@3"], m["hit@5"], m["hit@10"]) == (0.0, 1.0, 1.0, 1.0)
    assert m["mrr"] == 0.5
    assert m["first_hit_rank"] == 2
    assert m["ndcg@5"] == pytest.approx(1 / math.log2(3))
    assert m["page_recall@10"] == 1.0


def test_no_hit_gives_zeros():
    m = ev.question_metrics([result(1), result(2)], [50], relevant_in_corpus=1)
    assert m["hit@10"] == 0.0 and m["mrr"] == 0.0 and m["ndcg@5"] == 0.0
    assert m["first_hit_rank"] is None


def test_hit_beyond_rank_ten_is_not_counted_in_mrr_window():
    results = [result(i) for i in range(1, 11)]
    assert ev.question_metrics(results, [10], 1)["hit@10"] == 1.0
    assert ev.question_metrics(results, [10], 1)["hit@5"] == 0.0


def test_page_recall_counts_distinct_gold_pages():
    m = ev.question_metrics([result(20), result(20), result(21)], [20, 21, 22, 23], 4)
    assert m["page_recall@10"] == 0.5


def test_ndcg_perfect_ranking_is_one():
    m = ev.question_metrics([result(7), result(8), result(30)], [7, 8], relevant_in_corpus=2)
    assert m["ndcg@5"] == pytest.approx(1.0)


def test_tolerance_metric_counts_neighbouring_page():
    m = ev.question_metrics([result(100)], [101], 1)
    assert m["hit@5"] == 0.0 and m["hit@5_tol1"] == 1.0


def test_status_mix_and_words():
    m = ev.question_metrics([result(1, "reliable", 100), result(2, "requires_vision", 200)], [1], 1)
    assert m["top5_status"] == {"reliable": 1, "requires_vision": 1}
    assert m["top5_words_median"] == 150


def test_sign_test_values():
    assert ev.sign_test_p(7, 7) == 1.0
    assert ev.sign_test_p(10, 0) == pytest.approx(2 / 1024)
    assert ev.sign_test_p(0, 0) == 1.0


def test_paired_counts_better_worse_same():
    x = [{"hit@5": 0.0}, {"hit@5": 1.0}, {"hit@5": 1.0}]
    y = [{"hit@5": 1.0}, {"hit@5": 0.0}, {"hit@5": 1.0}]
    out = ev.paired(x, y, "hit@5")
    assert (out["better"], out["worse"], out["same"]) == (1, 1, 1)


def test_paired_direction_is_second_config_versus_first():
    out = ev.paired([{"mrr": 0.0}, {"mrr": 0.0}], [{"mrr": 1.0}, {"mrr": 0.5}], "mrr")
    assert (out["better"], out["worse"], out["same"]) == (2, 0, 0)


# ----------------------------------------------------------------------------- safety
def test_tree_fingerprint_detects_content_change(tmp_path):
    (tmp_path / "a.bin").write_bytes(b"1")
    first = ev.tree_fingerprint(tmp_path)
    assert first == ev.tree_fingerprint(tmp_path)
    (tmp_path / "a.bin").write_bytes(b"2")
    assert ev.tree_fingerprint(tmp_path) != first
    (tmp_path / "b.bin").write_bytes(b"1")
    assert ev.tree_fingerprint(tmp_path) != first


def _build_index(directory, pages_and_text):
    kb = ChromaKnowledgeBase(directory, FakeEmbeddings())
    docs = [Document(page_content=t, metadata={"page_number": p, "source_filename": "b.pdf"}) for p, t in pages_and_text]
    kb.add_documents(docs, "math")
    del kb


def test_end_to_end_on_tiny_indexes_never_touches_sources(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    _build_index(old, [(1, "primitive fonction intervalle derivee"), (2, "probabilite conditionnelle evenement"), (3, "suite convergente limite")])
    _build_index(new, [(1, "primitive fonction intervalle"), (1, "derivee primitive"), (2, "probabilite conditionnelle"), (3, "suite convergente")])
    questions = [
        {"id": "Q1", "category": "definition", "question": "primitive fonction", "gold_pages": [1]},
        {"id": "Q2", "category": "probability", "question": "probabilite conditionnelle", "gold_pages": [2]},
    ]
    before = (ev.tree_fingerprint(old), ev.tree_fingerprint(new))
    out = ev.run_evaluation(old, new, questions, ("hybrid", "bm25", "dense"), embeddings=FakeEmbeddings())
    assert out["sources_unchanged"] is True
    assert (ev.tree_fingerprint(old), ev.tree_fingerprint(new)) == before
    assert out["index_chunks"] == {"old": 3, "new": 4}
    assert set(out["details"]) == {f"{c}/{m}" for c in "ABC" for m in ("hybrid", "bm25", "dense")}
    assert out["summary"]["A/bm25"]["overall"]["hit@1"] == 1.0
    assert "A/hybrid" in out["summary"] and "B_vs_A/hybrid" in out["comparisons"]
    meta = {"timestamp": "t", "commit": "abc", "gold_sha256": "0" * 64, "n_questions": 2}
    report = ev.render_report(out, meta)
    assert "Hit@5" in report and "unchanged by the run: **True**" in report


def test_config_a_reads_old_index_and_b_c_read_new(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    _build_index(old, [(1, "primitive fonction")])
    _build_index(new, [(1, "primitive fonction"), (1, "primitive derivee"), (1, "primitive intervalle")])
    q = [{"id": "Q1", "category": "definition", "question": "primitive", "gold_pages": [1]}]
    out = ev.run_evaluation(old, new, q, ("bm25",), embeddings=FakeEmbeddings())
    assert out["details"]["A/bm25"][0]["relevant_chunks_in_index"] == 1
    assert out["details"]["B/bm25"][0]["relevant_chunks_in_index"] == 3
    assert out["details"]["C/bm25"][0]["relevant_chunks_in_index"] == 3
    assert len(out["details"]["A/bm25"][0]["top_pages"]) == 1


def test_source_change_during_run_is_reported(tmp_path, monkeypatch):
    old, new = tmp_path / "old", tmp_path / "new"
    _build_index(old, [(1, "primitive")])
    _build_index(new, [(1, "primitive")])
    q = [{"id": "Q1", "category": "definition", "question": "primitive", "gold_pages": [1]}]
    real = ev.tree_fingerprint
    calls = {"n": 0}

    def drifting(directory):
        calls["n"] += 1
        return real(directory) + ("x" if calls["n"] > 2 else "")

    monkeypatch.setattr(ev, "tree_fingerprint", drifting)
    out = ev.run_evaluation(old, new, q, ("bm25",), embeddings=FakeEmbeddings())
    assert out["sources_unchanged"] is False


def test_no_model_run_rejects_dense_mode(tmp_path):
    with pytest.raises(ValueError):
        ev.run_evaluation(tmp_path, tmp_path, [], ("dense",), use_model=False)
