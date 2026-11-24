# Milestone 6: Mathematical Understanding & Multimodal RAG, final technical report

Written 2026-11-24 from the repository state (not from earlier reports). Everything is committed locally;
**nothing was pushed**. Status categories: **COMPLETED** (implemented and validated), **IMPLEMENTED, NOT FULLY
VALIDATED** (code exists, evidence incomplete), **BLOCKED** (needs an external action).

**Milestone 6 is NOT complete.** Three things need you: the second annotation (a person), a real Gemini Vision
check of at least one page (your machine and key), and the dense/hybrid dev diagnostics (your machine, needs the
model downloads). The sealed-test evaluation cannot legitimately run before them.

## 1. Status by phase

| Phase | Status | Evidence | What is missing |
|---|---|---|---|
| 2 Math extraction, native | COMPLETED | tests (`test_math_native*`, `test_math_latex`), whole-book audit `evals/m6_audit/phase234_audit.json`: 11,564 items, 0 reliability-invariant violations (no reliable item without evidence, none with a private-glyph marker or invalid LaTeX), provenance (page + bbox) on every item | Native reads only 1,116 of 11,564 items reliably (about 10%) by design; the rest is flagged `uncertain` / `requires_vision` |
| 2 Math extraction, Gemini Vision | **BLOCKED** | code and mocked tests exist (`test_math_vision`); real attempts earlier returned HTTP 503/timeouts; 0 vision items exist | one real page processed and compared by a person with the rendered PDF page (section 7) |
| 3 Structured blocks | COMPLETED | 1,231 blocks, 0 duplicate ids, 0 dangling links, 0 pages out of range, all blocks have pages and bounding boxes | only 44 of 972 math blocks are fully reliable; use item/chunk status |
| 4 Math chunking | COMPLETED | real-tokenizer run on your machine (2026-11-23, `status/milestone-6-phase-4.md`): 1,650 chunks, max 256 word pieces, 0 over; this session: the chunk file equals the live index chunk-for-chunk (same multiset of texts), every chunk matches its block (type, chapter, pages), no formula line is split, default ingestion/retrieval source files are byte-identical to `92717ab` (before Phase 4) | the tokenizer could not be re-run in this environment (Hugging Face is blocked); the 2026-11-23 result stands as measured on your machine |
| 5 Math-aware tutoring | IMPLEMENTED, NOT FULLY VALIDATED | 66 new tests (compare 38, tutoring 12, quiz/evaluation 13, API 3), all with a scripted LLM | never run against real Gemini; answer quality and quiz quality were not judged by a person |
| 6 Retrieval evaluation (frozen 24) | COMPLETED | `docs/milestone6-retrieval-evaluation.md`, results in `evals/math_retrieval/results/` | single annotator |
| 6 Paraphrase v2 dataset | COMPLETED | 40 questions frozen (`d4a483c`), hashes verified, integrity tests | second annotation |
| 6 Second annotation | **BLOCKED** | blank sheet ready (`evals/math_paraphrase_v2/annotator_sheet_blank.md`), process in `evals/m6_diagnostics/second_annotation_process.md`, comparison code `math/agreement.py` (tested) | a mathematics teacher or you, blind to the first labels |
| 6 Dev diagnostics | harness IMPLEMENTED; BM25 part run; dense/hybrid **BLOCKED** | `math/dev_diagnostics.py`, 9 tests, BM25-only log `evals/m6_diagnostics/dev_bm25_only.txt` | run `scripts\run_dev_diagnostics.bat` on your machine |
| 6 Sealed evaluation | harness IMPLEMENTED; **BLOCKED by its own preconditions** | `math/sealed_eval.py`, 8 tests (refuses to run without a committed declaration of at most two candidates and a finished second annotation) | everything above |

## 2. What was built this session

### Phase 5: math-aware tutoring (commits `5f4d878`, `559e12b`, `649ea9a`)
Math mode switches on **only when the retrieved chunks carry `chunk_profile == "math"`**; all other courses keep
the original prompts and code paths (a test asserts the original tutor prompt is still used for a non-math course).
No graph topology, state schema, student-profile, memory or recommendation code was changed.

| File | Role |
|---|---|
| `src/edumind/math/tutoring.py` | typed context (`type: Définition / Théorème / Propriété / Méthode / Activité / Exemple / Exercice`, chapter, page, and a WARNING when the chunk's formulas are `uncertain` or `requires_vision`); the math tutor prompt; deterministic answer checks |
| `src/edumind/graph/nodes.py` | `answer` uses the math context and prompt in math mode and appends honest notes |
| `src/edumind/math/compare.py` | safe three-valued answer equivalence (`equivalent` / `different` / `unknown`) |
| `src/edumind/math/quiz.py` | validation of generated math quizzes |
| `src/edumind/learning/services.py` | `QuizService.generate` (math rules, validation, one regeneration) and `_evaluate` (equivalence-aware grading) |

**A. Explanations.** The prompt requires: only course context for definitions/theorems/formulas; LaTeX between `$...$`; say which kind of result is relied on and cite its page; step by step (formula, every variable and its domain, assumptions, application); an Activité or Exercice is not a stated result; do not rely on formulas of a passage marked WARNING.

**B. Question answering and honesty.** The model must set `insufficient_context` and say what is missing instead of guessing. After the answer, code checks it and appends a note when (1) a cited page is not among the retrieved pages (in the JSON `cited_pages` or written as "p. N"/"page N"), (2) a cited page has unreliable formulas, (3) a formula written in the answer does not appear in the retrieved course text (reported as possibly an intermediate step, not deleted). A reply that is not valid JSON falls back to the existing "could not produce a reliable answer" message with `insufficient_context = true`. Limit: these are lexical checks; they catch fabricated page numbers and visibly new formulas, not every wrong statement.

**C. Quizzes.** In math mode the quiz prompt adds rules (one exact answer, LaTeX, base questions on definitions/theorems/methods, never compute from a WARNING passage, step-by-step explanation, distinct MCQ options). Each question is then checked: cited file and page were retrieved; LaTeX delimiters/brackets balanced; MCQ options distinct and not mathematically equivalent; the explanation exists and is not a copy of the answer; and an **independent solving pass** (one extra LLM call that never sees the expected answer) must reach an equivalent answer. A definite mismatch triggers one regeneration with the validator's reasons, then a clear error (HTTP 422 on `/quizzes/generate`; the tutor's quiz node already turns this into a friendly message). Answers that cannot be compared mathematically (plain text) are counted as `unverified`, never as wrong; `math_validation` in the response reports how many questions were verified. Limit: the solver is the same model family as the generator, so a shared mistake can pass.

**D. Answer evaluation.** Short answers and MCQ options that are mathematically equivalent to the reference are graded correct (`2x+1` = `1 + 2*x`, `\frac12` = `0,5`, `y = 2x+1` = `2x+1`, `(x+1)^2` = `x^2+2x+1`, `sin²+cos²` = `1`) without an LLM call. Answers that are not equivalent go to the LLM together with the automatic finding ("NOT equivalent", plus "numerically close, may be rounding" when relevant) and a rubric requiring the **specific error** to be named (sign, missing term, wrong formula, wrong assumption, first incorrect step). Equivalence can only upgrade a grade; a "different" verdict is a hint, never an automatic zero. Parsing is whitelisted (no `eval` of student text; hostile input such as `__import__('os')`, `9^9^9^9`, 8-digit numbers is rejected or answers `unknown`). Inequalities, intervals and free-text answers are out of scope (`unknown`).

**E. Integration.** LangGraph topology, adaptive difficulty, student profile, recommendations, conversational memory and source citations are unchanged; the existing 347-test baseline still passes.

### Audit, diagnostics and evaluation tooling
- `scripts/audit_m6_artifacts.py` + `evals/m6_audit/phase234_audit.json` (commit `493e53e`): read-only audit (the index is read from a temporary copy).
- `src/edumind/math/dev_diagnostics.py`, `scripts/dev_bm25_only.py`, `scripts/run_dev_diagnostics.bat` (commit `8e471dd`).
- `src/edumind/math/sealed_eval.py`, `src/edumind/math/agreement.py`, `scripts/check_vision_output.py`.

## 3. Findings from the audit
1. No reliability invariant is violated anywhere in the book (section 1).
2. `chapter_number` in the structure and chunk metadata **is not a unique chapter key**: the book restarts numbering per part, so numbers 1-7 each cover two chapters (for example 1 = *Nombres Complexes* and *Limite et continuité*; 8 = *Calcul intégral*; 9 = *Suites réelles*). Any chapter-level metric must use the physical page range (the dev and sealed tooling use the 16-chapter page table) or (number, title). This was not a bug in retrieval, but it would silently corrupt a chapter-level evaluation that trusted the metadata.
3. Native extraction finds no `√` glyphs at all (radicals are vector drawings) and only 5 of 800 arrows are reliable: consistent with the documented need for Vision.
4. 3 blocks have no chapter (front matter); page 2 has no chunk.

## 4. Retrieval evaluation methodology (summary)
- Frozen 24-question benchmark (`evals/math_retrieval/questions.json`, SHA-256 `feace3df…260c9`, unchanged): used only as the no-harm check.
- Paraphrase v2: 40 French student-style questions, 10 development (diagnosis) and 30 sealed test, frozen in `d4a483c` (`dev.json` SHA-256 `86e8e194…ded0`, `test.json` `2307f076…3a6`). Gold labels come from one annotator, blind from the book, verified on rendered pages; flags T (terminology differs) and C (coverage partial). Questions were drafted after seeing earlier failures (bias note in the dataset README).
- Post-hoc V3/V4 sensitivity (`evals/math_retrieval/sensitivity_v3_v4_posthoc.json`, version 2, `59077c2`): evidence tiers core / supporting / alternative method / mentioned-not-scored; always reported separately and labelled post hoc.
- Adoption criterion (practical, not statistical proof): sealed-test page-deduplicated hybrid Hit@5 up by 15 points, MRR not lower, no frozen-24 category worse by more than one question. If no candidate qualifies the baseline stays.
- Protocol enforced in code: the dev tool can only load `dev.json` (hash-checked); the sealed tool refuses without (a) a committed, unmodified `evals/m6_diagnostics/candidates_declared.json` naming the baseline and at most two candidates, (b) `second_annotation/agreement_summary.json`, (c) a matching `test.sha256`, (d) no earlier run of the same declaration. The sealed file is not even hashed before the other preconditions pass. Every run is appended to `evals/m6_diagnostics/sealed_runs.jsonl`.

## 5. Development diagnostics (what exists, what was run)
Hypotheses H1 candidate-pool size, H2 BM25/dense complementarity and fusion constant, H3 header influence, H4 duplicate-page crowding, H5 hyphenation/accents, H6 embedder (MiniLM vs `paraphrase-multilingual-MiniLM-L12-v2` and `multilingual-e5-small`, plus a French synonym probe). 23 configurations with the two alternative embedders, single-factor first, combinations declared in code before any result. Per experiment the report records the exact configuration, metrics (Hit@1/3/5/10, MRR, nDCG@5, chapter hit@5, duplicate-page share), per-question first-hit ranks, questions better/worse than baseline, latency, determinism across repeated runs, embedding time, and the models' max sequence length (the L12 multilingual model truncates at 128 tokens, which handicaps it on 256-piece chunks: this is part of the comparison, not hidden).

**Run so far (BM25 only, this environment, 10 dev questions):** raw Hit@5 was 0.6 in every text variant (as indexed, header removed, hyphenation repaired); page de-duplication raised Hit@10 from 0.6 to 0.7 and removed duplicate pages from the top 5 (0.08 to 0.0); accent folding **lowered** Hit@1 from 0.6 to 0.5. With 10 questions each step is 0.1: these are observations, not evidence.

**Not run:** every dense and hybrid experiment (needs `sentence-transformers` and model downloads, unavailable here). **No candidates are shortlisted**, because choosing any from BM25-only numbers would be unjustified. Do not replace the production embedder on the strength of 10 dev questions.

## 6. Second annotation
Blocked on a person. The sheet has 10 questions and no labels. The annotator must not open `dev.json`, `test.json`, `gold_labels_notes.md` or the Project gold docs. When the filled sheet comes back, transcribe it unchanged into the record format in `math/agreement.py`, run `compare`, store the result as `evals/math_paraphrase_v2/second_annotation/agreement_summary.json` (which also unlocks the sealed tool), and list every disagreement side by side with the rendered pages. Agreement is reported as counts and Jaccard overlaps, never forced, and the frozen labels are never edited automatically.

## 7. Vision validation (BLOCKED, external)
Vision is validated only after a real page was processed and a person compared it with the rendered PDF page. From PowerShell on your machine (the key is typed hidden, kept in this window only, never written to a file):

```powershell
cd "C:\Users\USER\Documents\study doc\projet extern\edumind-ai"
$s = Read-Host "Gemini API key" -AsSecureString
$env:GEMINI_API_KEY = [System.Net.NetworkCredential]::new("", $s).Password
python -m edumind math-extract "data/sample_courses/math_bac technique_book.pdf" --pages 44 --backend vision --max-vision-pages 1 --max-retries 2 --timeout 170 --output data/math/vision_p44.jsonl
Remove-Item Env:GEMINI_API_KEY
python scripts/check_vision_output.py data/math/vision_p44.jsonl
```
(`data\math\run_vision_retry.bat` does the same with model fallbacks.) `check_vision_output.py` checks status `vision_ok`, LaTeX validity, provenance and that no key-like string is in the file; it always prints "MANUAL CHECK REQUIRED". Then open page 44 of the PDF and compare each printed item; only that comparison can validate Vision. Use a **new** key: the one shared earlier is compromised.

## 8. Tests (this environment, device VM Python with the project's packages)
Baseline at the start of the session: 347 passed, 1 skipped, 1 xfailed. After Phase 5 and tooling: see the final numbers in the commit history and the last section of the final report; the skipped test is the real-tokenizer test (tokenizer not downloadable here) and the xfail was already present. The Phase 5 tests assert behaviour (prompts, notes, rejection, grading, hostile input) rather than only that code runs; no mutation testing was done on the Phase 5 tests.

## 9. Known limitations
- Phase 5 was exercised with scripted LLMs only; real Gemini output may break assumptions (JSON shape, LaTeX style). The math tutor falls back safely on invalid JSON.
- About 73% of chunks are `requires_vision`; their formulas are unverified, so explanations on those pages carry the WARNING note rather than formulas.
- Equivalence checking covers expressions and equations in one or a few variables; not inequalities, intervals, sets, matrices or free text.
- Quiz solving pass shares the generator's blind spots; `unverified` questions are accepted.
- Dev set is 10 questions and the sealed set 30: one question is 10 or 3.3 points; intervals are wide (Wilson 95% intervals are reported).
- Gold labels are one annotator until the second pass; questions were drafted after seeing earlier failures.
- MiniLM `max_seq_length` is 256 word pieces; the French-capable alternatives differ (128 for the L12 multilingual MiniLM).
- Git in the device sandbox cannot delete its own lock files, so many `.git/stale-*` files exist; harmless, removable once deletion is allowed.

## 10. Windows commands (PowerShell, from the project folder)
```powershell
cd "C:\Users\USER\Documents\study doc\projet extern\edumind-ai"
.\.venv\Scripts\Activate.ps1
python -m pytest -q                                   # full test suite
$env:GEMINI_API_KEY = "<typed locally, never committed>"   # needed for tutor answers and quizzes
python -m edumind.api                                  # API on http://127.0.0.1:8000
python -m edumind math-chunk "data/sample_courses/math_bac technique_book.pdf"   # chunk check with the real tokenizer
python scripts/audit_m6_artifacts.py                   # offline audit report
.\scripts\run_dev_diagnostics.bat                      # dev-only retrieval diagnostics (needs internet for the models)
python -m edumind.math.sealed_eval                     # refuses until its preconditions are met (exit code 3)
```
Rebuilding the math index (only if needed): `data\math\rebuild_math_index.bat` (checks the limit, keeps the backup, re-ingests course `math`); it was run successfully on 2026-11-23 and `data\chroma_db_backup_before_math_profile` is preserved.
