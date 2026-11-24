"""Dev-only diagnostics harness: guards, text variants, fusion helpers, end-to-end with a fake embedder."""

import hashlib
import inspect
import json
import shutil
from pathlib import Path

import numpy as np
import pytest

from edumind.math import dev_diagnostics as dd

ROOT = Path(__file__).resolve().parents[1]
V2 = ROOT / "evals" / "math_paraphrase_v2"


def test_only_the_dev_split_can_be_loaded(tmp_path):
    assert len(dd.load_dev_questions(V2 / "dev.json")) == 10
    with pytest.raises(ValueError, match="only dev.json"):
        dd.load_dev_questions(V2 / "test.json")
    copy = tmp_path / "other.json"
    shutil.copy(V2 / "dev.json", copy)
    with pytest.raises(ValueError, match="only dev.json"):
        dd.load_dev_questions(copy)


def test_modified_dev_file_is_refused(tmp_path):
    shutil.copy(V2 / "dev.json", tmp_path / "dev.json")
    shutil.copy(V2 / "dev.sha256", tmp_path / "dev.sha256")
    (tmp_path / "dev.json").write_text((V2 / "dev.json").read_text(encoding="utf-8") + " ", encoding="utf-8")
    with pytest.raises(ValueError, match="modified"):
        dd.load_dev_questions(tmp_path / "dev.json")


def test_module_never_references_the_sealed_file_name():
    assert "test.json" not in inspect.getsource(dd)


def test_text_variants():
    assert dd.strip_header("Header (p. 3)\nbody text") == "body text"
    assert dd.strip_header("no newline") == "no newline"
    assert dd.repair_hyphenation("une fonction dériv- able et peut-être continue") == \
        "une fonction dérivable et peut-être continue"
    assert dd.repair_hyphenation("x - y et a-b") == "x - y et a-b"  # spaced minus / compounds untouched
    assert dd.fold_accents("dérivée") == "derivee"
    assert dd.tokenize("Dérivée", fold=True) == ["derivee"]
    assert dd.tokenize("Dérivée") == ["dérivée"]


def test_chapter_of_uses_the_physical_page_table():
    assert dd.chapter_of(7) == 1 and dd.chapter_of(34) == 1 and dd.chapter_of(35) == 2
    assert dd.chapter_of(392) == 16 and dd.chapter_of(3) is None and dd.chapter_of(393) is None


def test_rrf_and_dedup_helpers():
    assert dd.rrf([[1, 2, 3], [3, 2, 9]], 60)[:2] == [3, 2]  # 1/63+1/61 > 2/62
    pages = [10, 10, 11, 12, 11]
    assert dd.dedup_pages([0, 1, 2, 3, 4], pages) == [0, 2, 3]


def test_question_row_metrics():
    pages = [5, 6, 7, 8]
    row = dd.question_row([0, 1, 2, 3], pages, [7], [1])
    assert row["first_hit_rank"] == 3 and row["hit@1"] == 0 and row["hit@3"] == 1
    assert row["mrr"] == pytest.approx(1 / 3)
    miss = dd.question_row([0, 1], pages, [8], [1])
    assert miss["first_hit_rank"] is None and miss["mrr"] == 0 and miss["hit@10"] == 0


class BagEmbedder:
    """Deterministic hashing bag-of-words embedder (no model download)."""

    def __init__(self, name="fake", dim=64):
        self.name, self.dim = name, dim

    def encode(self, texts, is_query):
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for row, text in enumerate(texts):
            for token in dd.tokenize(text):
                out[row, int(hashlib.md5(token.encode()).hexdigest(), 16) % self.dim] += 1
        norms = np.linalg.norm(out, axis=1, keepdims=True)
        return out / np.where(norms == 0, 1, norms)


def synthetic_chunks():
    topics = ["limite continuité", "dérivée tangente", "primitive intégrale", "logarithme produit somme",
              "suite croissante", "complexe module", "plan vecteur normal", "probabilité conditionnelle"]
    chunks = []
    for i, topic in enumerate(topics * 3):
        page = 7 + i * 3
        chunks.append({"text": f"Chapitre — {topic} (p. {page})\nle sujet {topic} variante {i} dériv- able",
                       "metadata": {"page_number": page, "chunk_status": "reliable"}})
    return chunks


def synthetic_questions():
    return [{"id": "Q1", "question": "dérivée tangente", "gold": {"primary_pages": [10], "gold_chapters": [1]}},
            {"id": "Q2", "question": "module complexe", "gold": {"primary_pages": [7 + 5 * 3], "gold_chapters": [3]}}]


def test_end_to_end_with_fake_embedders(tmp_path):
    embedders = {"minilm": BagEmbedder("a"), "alt": BagEmbedder("b", 32)}
    report = dd.run_diagnostics(synthetic_questions(), synthetic_chunks(), embedders, tmp_path / "cache", ["alt"])
    names = [e["config"]["name"] for e in report["experiments"]]
    assert names[0] == "B0_baseline" and "H6_alt_hybrid" in names and "C3_alt_pool30_dedup" in names
    base = report["experiments"][0]
    assert all(v == 0 for v in base["delta_vs_baseline"].values())
    assert all(e["deterministic_across_runs"] for e in report["experiments"])
    assert report["experiments"][0]["metrics"]["hit@10"] == 1.0
    assert set(report["probe"]) == {"minilm", "alt"}
    # cache is reused: a second run encodes nothing
    again = dd.run_diagnostics(synthetic_questions(), synthetic_chunks(), embedders, tmp_path / "cache", ["alt"])
    assert all(seconds == 0.0 for seconds in again["embedding_seconds"].values())
    assert "| B0_baseline |" in dd.render_markdown(report)


def test_grid_declares_combinations_up_front_and_is_bounded():
    grid = dd.experiment_grid(["a", "b"])
    assert len(grid) < 40
    assert [c.name for c in grid if c.factor == "combo"] == [
        "C1_pool30_dedup", "C2_pool30_dedup_noheader", "C3_a_pool30_dedup", "C3_b_pool30_dedup"]
