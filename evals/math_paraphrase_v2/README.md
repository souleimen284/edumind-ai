# Math paraphrase evaluation v2 (frozen 2026-11-24)

40 French student-style paraphrase questions on the Bac technique maths textbook (16 chapters).
- `dev.json`: 10 development questions (diagnosis only). `test.json`: 30 sealed test questions.
- `dev.sha256`, `test.sha256`: SHA-256 of each file (checked by `tests/test_paraphrase_v2_dataset.py`).
- `question_list_and_design.md`, `gold_labels_notes.md`: design, bias note and the full label table with notes.
- `annotator_sheet_blank.md`: blank sheet for the second annotation.
- `sensitivity_v3_v4_posthoc.json` (in `evals/math_retrieval/`): separate post-hoc analysis for frozen V3/V4.

Rules
1. Never edit `dev.json` or `test.json` after the freeze; a correction means a new versioned dataset with a new hash.
2. The sealed test split must not be used for tuning, inspected for per-question failures, or run before the retrieval candidates (at most two) are declared. Each sealed run is logged.
3. The original 24-question benchmark (`evals/math_retrieval/questions.json`) is unchanged and is used only as the no-harm check.
4. Adoption criterion (practical, not statistical proof): page-deduplicated hybrid Hit@5 on the sealed test +15 points, MRR not lower, and no frozen-24 category worse by more than one question.
5. Labels are from one annotator (Claude, blind from the book). Second annotation pending: a mathematics teacher preferred, otherwise the project owner. Disagreements are recorded separately and never forced; no Claude-generated annotation substitutes for it.
6. Questions were drafted after reviewing earlier retrieval failures (potential bias, not eliminated); questions with `question_origin: user` were written by the project owner.
7. Flags: T = textbook terminology differs from the question; C = textbook coverage partial. Flags describe the gap and do not change labels.
