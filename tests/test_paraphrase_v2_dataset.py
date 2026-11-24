"""Integrity checks for the frozen math paraphrase v2 dataset (no retrieval, no model)."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
V2 = ROOT / "evals" / "math_paraphrase_v2"
FROZEN24 = ROOT / "evals" / "math_retrieval"
FROZEN24_SHA = "feace3df3d88d8dcbbb4aa05702f5f18803af8366bf33c450009bd2844a260c9"
STARTS = [7, 35, 59, 78, 99, 117, 143, 167, 193, 221, 241, 257, 275, 307, 331, 366, 393]


def _chapter(page):
    return max(i + 1 for i, s in enumerate(STARTS) if page >= s)


def _load(split):
    raw = (V2 / f"{split}.json").read_bytes()
    return raw, json.loads(raw.decode("utf-8"))


def test_hashes_match_files():
    for split in ("dev", "test"):
        raw, _ = _load(split)
        recorded = (V2 / f"{split}.sha256").read_text().split()[0]
        assert hashlib.sha256(raw).hexdigest() == recorded, f"{split}.json changed after the freeze"


def test_split_sizes_and_ids():
    _, dev = _load("dev")
    _, test = _load("test")
    assert len(dev["questions"]) == 10 and len(test["questions"]) == 30
    ids = [q["id"] for q in dev["questions"] + test["questions"]]
    assert sorted(ids) == [f"Q{i:02d}" for i in range(1, 41)]
    assert len(set(ids)) == 40


def test_every_chapter_in_sealed_test_with_in_chapter_answer():
    _, test = _load("test")
    for c in range(1, 17):
        ok = [
            q for q in test["questions"]
            if q["chapter"] == c and any(_chapter(p) == c for p in q["gold"]["primary_pages"])
        ]
        assert ok, f"chapter {c} has no sealed-test question answered in that chapter"


def test_gold_structure():
    for split in ("dev", "test"):
        _, data = _load(split)
        for q in data["questions"]:
            g = q["gold"]
            assert g["primary_pages"], q["id"]
            assert not set(g["primary_pages"]) & set(g["supporting_pages"]), q["id"]
            assert all(1 <= p <= 392 for p in g["primary_pages"] + g["supporting_pages"]), q["id"]
            assert q["chapter"] in g["gold_chapters"], q["id"]
            assert q["question"].strip()


def test_student_style_count():
    _, dev = _load("dev")
    _, test = _load("test")
    ss = [q["id"] for q in dev["questions"] + test["questions"] if q["style"] == "SS"]
    assert len(ss) == 10
    assert sum(1 for q in dev["questions"] if q["style"] == "SS") == 3


def test_original_benchmark_untouched_and_sensitivity_separate():
    raw = (FROZEN24 / "questions.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == FROZEN24_SHA
    sens = json.loads((FROZEN24 / "sensitivity_v3_v4_posthoc.json").read_text(encoding="utf-8"))
    assert "POST HOC" in sens["status"]
    assert sens["original_questions_sha256"] == FROZEN24_SHA


def test_sensitivity_tiers_are_consistent():
    sens = json.loads((FROZEN24 / "sensitivity_v3_v4_posthoc.json").read_text(encoding="utf-8"))
    assert sens["version"] == 2
    frozen = {q["id"]: q for q in json.loads((FROZEN24 / "questions.json").read_text(encoding="utf-8"))["questions"]}
    by = {q["id"]: q for q in sens["questions"]}
    assert set(by) == {"V3", "V4"}
    for qid, q in by.items():
        assert q["original_gold_pages"] == frozen[qid]["gold_pages"], qid
        tiers = q["tiers"]
        core, sup = set(tiers["core"]), set(tiers["supporting"])
        alt, ment = set(tiers["alternative_method"]), set(tiers["mentioned_not_scored"])
        assert core and not (core & sup) and not (core & alt) and not (sup & alt), qid
        assert not (ment & (core | sup | alt)), qid
        sets = q["analysis_sets"]
        assert set(sets["original"]) == set(q["original_gold_pages"])
        assert set(sets["core_only"]) == core
        assert set(sets["core_plus_supporting"]) == core | sup
        for name, pages in sets.items():
            assert not (set(pages) & ment), (qid, name)
    assert by["V3"]["tiers"]["core"] == [343] and 342 in by["V3"]["tiers"]["supporting"]
    assert by["V4"]["tiers"]["core"] == [377]
    assert by["V4"]["tiers"]["alternative_method"] == [373, 374]
    assert by["V4"]["tiers"]["mentioned_not_scored"] == [376]
    assert 372 in by["V4"]["tiers"]["supporting"]
    assert set(by["V4"]["analysis_sets"]["core_plus_supporting_plus_alternative_method"]) == {372, 373, 374, 375, 377, 383}
