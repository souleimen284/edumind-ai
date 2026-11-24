# Milestone 6: retrieval evaluation, old index vs new index

Retrieval only. No LLM, no Gemini or other API calls. Nothing here tunes the system.

## What is compared

| Config | Index | BM25 tokenizer |
|---|---|---|
| A | old index (default chunking, 435 chunks, backup `data/chroma_db_backup_before_math_profile`) | default |
| B | new index (math chunking profile, 1,650 chunks, `data/chroma_db`) | default |
| C | new index | math tokenizer (`EDUMIND_BM25_TOKENIZER=math` equivalent) |

Each config is queried in three modes: **hybrid** (the production retriever: dense + BM25 + RRF), **bm25** only and **dense** only (MiniLM). Top 10 chunks per query, library defaults (no candidate pool tuning).

## Questions and gold labels (frozen)

- `evals/math_retrieval/questions.json`: 24 French questions, 4 in each of 6 categories: definition, theorem, formula_lookup (asked in words), method, paraphrase (wording deliberately different from the book), probability.
- Gold = physical PDF pages (1-392, the same numbering as `page_number` in both indexes). Rule: a page is relevant if it states/defines the concept, gives the formula/theorem, or shows the method (course box, worked example, course summary). Pages that only reuse the concept in exercise statements are not relevant.
- **Independence from the new structure output:** one annotator (Claude) searched the raw PyMuPDF text of the PDF by keyword and read the matching pages. No `structure.jsonl`, chunk file or index output was used. Formulas are not extractable as text, so labels rely on the words, headings and summary pages around them.
- **Frozen before any comparison:** `questions.sha256` holds the SHA-256 of `questions.json` (committed in `5f4fba4`). The runner refuses to start if the file changed.

## Metrics

Hit@1/3/5/10 (any retrieved chunk whose `page_number` is gold), MRR (first hit within the top 10), nDCG@5 (binary relevance; ideal list uses the number of relevant chunks that exist in that index, max 5), page recall@10 (share of gold pages covered), Hit@5 with a +-1 page tolerance, median query latency, and what the top-5 looks like (median words and word pieces, chunk-status mix `reliable` / `uncertain` / `requires_vision` / `no_math` for the new index). Results are also broken down by category, and configs are compared question by question (better / worse / same, exact sign test).

## Safety

The live index and the backup are never opened directly. The runner copies both folders to a temporary directory, queries the copies, and fingerprints both source folders (SHA-256 over every file) before and after; the report states whether they were unchanged. Tests cover this (including a simulated change during the run).

## How to run

- BM25 only, no model needed: `python -m edumind.math.retrieval_eval --no-model --name bm25_only`
- Everything (needs the MiniLM model): `scripts\run_math_eval.bat` (also runs the chunking reproducibility check). Output: `evals/math_retrieval/results/<name>.json` and `.md`.

## Limitations

1. **Small and single-annotator.** 24 questions, one annotator, page-level labels, not verified by a teacher; formula content could not be read from extracted text. Differences of one or two questions are noise (the sign test has little power at n = 24).
2. **Chunk size changes what a "hit" means.** Old chunks are about one per page (about 386 words). New chunks are about 4 per page (about 126 words), so ten new chunks cover fewer distinct pages than ten old ones. This can lower Hit@10, page recall and nDCG for the new index without the retrieved text being worse. MRR counts chunk ranks, so several chunks from the same page occupy several ranks.
3. **nDCG is not strictly comparable** between indexes because the ideal list depends on how many relevant chunks each index contains.
4. **Chunking and truncation are measured together.** The old index was truncated by the embedder (median chunk seen: 46%); the new one is not. The evaluation measures the whole change, not chunking in isolation.
5. **Retrieval is not answer quality.** No LLM answers were generated, no reranker was used, and formula correctness is not measured. About 73% of new chunks are `requires_vision`: they are found, but their formulas are not verified.
6. **Latency is only indicative.** BM25 rebuilds its index from the whole course on every query, so it scales with chunk count (1,650 vs 435); embeddings and disk caching also vary between runs. Single run.
7. **Questions are written in the book's vocabulary** apart from the four paraphrase items; real student questions may differ.
8. **No tuning afterwards.** The questions, labels and configurations were fixed before the first run. If the system is changed because of these results, a fresh question set is needed to judge the change.
