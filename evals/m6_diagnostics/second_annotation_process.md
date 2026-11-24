# Paraphrase v2: second-annotation process

Annotator: a mathematics teacher (preferred) or the project owner. **No Claude-generated annotation is used as a substitute.**

## Materials (blind)
- Only `evals/math_paraphrase_v2/annotator_sheet_blank.md` (10 questions, no labels) and the textbook PDF.
- WARNING for whoever annotates: `evals/math_paraphrase_v2/dev.json`, `test.json` and `gold_labels_notes.md` contain the first annotator's labels. Do not open them, nor the Project documents with the gold draft, before finishing.

## Instructions on the sheet
For each question: primary pages (the page that states the answer; read the page itself), supporting pages (activity, solved example with solution, summary), one line of justification and an ambiguity note. "No page answers this fully" is an acceptable answer. Physical PDF page numbers.

## After the sheet is returned
1. Do not edit the frozen files. Save the returned sheet unchanged, stating the annotator's exact role.
2. Transcribe it into the record format of `src/edumind/math/agreement.py` and run `compare`: identical primary sets, Jaccard overlap, overlap including supporting pages, "no page answers fully" count. Counts, not kappa (ten questions).
3. List every disagreement with both versions and the rendered content of the disputed pages. Record resolutions in a separate note; never force agreement and never edit the frozen dataset. A label shown to be wrong goes into a separate versioned corrections file; decide with the project owner whether to evaluate with original labels, corrected labels, or both (reported separately).
4. Save the comparison as `evals/math_paraphrase_v2/second_annotation/agreement_summary.json` (this also unlocks `sealed_eval`).
5. Test-question disagreements are kept out of any tuning decision. Every result table states that labels are one annotator plus a 10-question second pass.
