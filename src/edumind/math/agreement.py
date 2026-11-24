"""Agreement between the first gold labels and a human second annotation (Milestone 6).

Counts and set overlaps only: with ten questions a coefficient such as kappa would mislead.
This module never edits labels. Disagreements are returned side by side for a person to review;
they are not resolved or forced here.

Second-annotation record format (transcribed unchanged from the filled sheet):
    {"annotator_role": "mathematics teacher" | "project owner (not necessarily a teacher)",
     "answers": {"Q03": {"primary": [10], "supporting": [19], "no_page_answers_fully": false,
                         "note": "..."}, ...}}
"""

from __future__ import annotations


def jaccard(a: set[int], b: set[int]) -> float:
    return 1.0 if not a and not b else len(a & b) / len(a | b)


def compare(first_labels: dict[str, dict], second: dict) -> dict:
    """first_labels: {id: {"primary_pages": [...], "supporting_pages": [...]}} from the frozen files."""
    answers = second["answers"]
    unknown = sorted(set(answers) - set(first_labels))
    if unknown:
        raise ValueError(f"second annotation names unknown question ids: {unknown}")
    rows, disagreements = [], []
    for qid in sorted(answers):
        a1 = set(first_labels[qid]["primary_pages"])
        s1 = set(first_labels[qid].get("supporting_pages", []))
        a2 = set(answers[qid].get("primary", []))
        s2 = set(answers[qid].get("supporting", []))
        row = {
            "id": qid,
            "identical_primary": a1 == a2,
            "primary_jaccard": round(jaccard(a1, a2), 3),
            "primary_overlap": bool(a1 & a2),
            "primary_or_supporting_jaccard": round(jaccard(a1 | s1, a2 | s2), 3),
            "second_says_no_page_answers_fully": bool(answers[qid].get("no_page_answers_fully")),
        }
        rows.append(row)
        if not row["identical_primary"]:
            disagreements.append({
                "id": qid, "first_primary": sorted(a1), "second_primary": sorted(a2),
                "first_supporting": sorted(s1), "second_supporting": sorted(s2),
                "second_note": answers[qid].get("note", ""),
                "status": "unresolved: needs review of the rendered pages; not forced",
            })
    n = len(rows)
    return {
        "annotator_role": second["annotator_role"],
        "questions_compared": n,
        "identical_primary_sets": sum(r["identical_primary"] for r in rows),
        "primary_sets_overlapping": sum(r["primary_overlap"] for r in rows),
        "mean_primary_jaccard": round(sum(r["primary_jaccard"] for r in rows) / n, 3) if n else None,
        "second_no_page_answers_fully": sum(r["second_says_no_page_answers_fully"] for r in rows),
        "per_question": rows,
        "disagreements": disagreements,
        "limitation": "first annotator plus a small second pass; not a full independent verification",
    }
