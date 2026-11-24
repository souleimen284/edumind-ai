import pytest

from edumind.math.agreement import compare, jaccard

FIRST = {"Q1": {"primary_pages": [10], "supporting_pages": [19]},
         "Q2": {"primary_pages": [13, 14], "supporting_pages": []},
         "Q3": {"primary_pages": [50], "supporting_pages": []}}


def test_jaccard():
    assert jaccard({1}, {1}) == 1 and jaccard({1, 2}, {2, 3}) == pytest.approx(1 / 3) and jaccard(set(), set()) == 1


def test_counts_and_disagreements_are_reported_not_resolved():
    second = {"annotator_role": "project owner (not necessarily a teacher)", "answers": {
        "Q1": {"primary": [10], "supporting": [19]},
        "Q2": {"primary": [14], "supporting": [], "note": "13 is only an activity"},
        "Q3": {"primary": [], "no_page_answers_fully": True}}}
    result = compare(FIRST, second)
    assert result["questions_compared"] == 3
    assert result["identical_primary_sets"] == 1 and result["primary_sets_overlapping"] == 2
    assert result["second_no_page_answers_fully"] == 1
    assert [d["id"] for d in result["disagreements"]] == ["Q2", "Q3"]
    assert all("not forced" in d["status"] for d in result["disagreements"])
    assert result["annotator_role"].startswith("project owner")


def test_unknown_question_is_rejected_and_inputs_are_not_modified():
    import copy
    before = copy.deepcopy(FIRST)
    with pytest.raises(ValueError):
        compare(FIRST, {"annotator_role": "x", "answers": {"Q9": {"primary": [1]}}})
    assert FIRST == before
