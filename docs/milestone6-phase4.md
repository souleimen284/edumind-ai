# Milestone 6, Phase 4: math chunking profile and math-aware retrieval inputs

Status: implemented, local commit only. The default chunking profile and all M1-M5 behaviour are unchanged.
Vision stays optional and unvalidated (Phase 2 is not declared complete).

## Why
The default chunker measures "tokens" as words plus punctuation (`approximate_token_count`, limit 700). The embedder
(`all-MiniLM-L6-v2`) truncates at 256 **word pieces**. Measured on the indexed math course: 435 chunks, median 553
word pieces, 86% over 256, the embedder saw a median 46% of a chunk.

## What was added
- `src/edumind/math/chunking.py`: `MathChunker`, `load_piece_counter`, `chunk_report`, `math_chunks_for_pdf`.
- `src/edumind/math/textutils.py`: `plain_language`, `math_tokenize`, `bm25_options`.
- `src/edumind/math/chunk_cli.py`: `python -m edumind math-chunk "<pdf>"` (tokenizer only, no embeddings, no API).
- `python -m edumind ingest <course> <pdf> --chunking-profile math` (default stays `default`).
- Opt-in math BM25 tokens: `EDUMIND_BM25_TOKENIZER=math` (CLI `ask` and the API app; default tokenizer unchanged).
- `MathBlock` keeps its lines in memory (not serialised) so a chunk can know which formula items sit on its lines.

## Rules of the math profile
1. **Measured with the real tokenizer**: word pieces including special tokens, `max_pieces = 256`, target about 150
   words. There is no approximate fallback: if the tokenizer cannot be loaded the command stops with an error.
2. **Hard limit**: the text that is embedded (header + body) never exceeds 256; the chunker raises instead of truncating.
   `math-chunk` re-measures the final text independently and exits with code 3 if any chunk is over.
3. **Block-aware**: a chunk never crosses a block (Définition, Théorème, Activité, Exercice, ...).
4. **Formula-atomic**: a line is never cut. If the optional spoken rendering makes a line too long, the rendering is
   dropped first. Only a line that cannot fit even alone is split at word boundaries, and the chunk is flagged `split_unit`.
5. **Header in every chunk** (counted in the budget): chapter, section, heading, block label, page.
6. **Plain-language rendering** (French) is appended in brackets to reliable formula lines only ("∫" -> "intégrale",
   "x^{2}" -> "x puissance 2"). Uncertain and Vision-required lines are kept exactly as read.
7. **Status per chunk**: `chunk_status` is the weakest status among the formula items on the chunk's own lines
   (`reliable`, `uncertain`, `requires_vision`, or `no_math`); `block_status` and the item counts are also stored.
   Vision pages are never marked reliable.
8. Dropped from the indexed text: the marker line (carried by the header) and lines made only of bracket glyphs.

## Chunk metadata (all Chroma-safe scalars)
`chunk_profile, block_id, block_type, block_label, chapter_number (-1 = none), chapter_title, section, pages,
block_status, chunk_status, n_reliable, n_uncertain, n_requires_vision, pieces, split_unit, related_block_ids`, plus the
usual `course_id, source_filename, source_path, page_number, chunk_index`. Retrieval already returns this metadata with
each result.

## Check with a stand-in tokenizer (1.6 pieces per word; NOT the real limit)
Whole book: 1,560 chunks, median 172 pieces / 106 words, max 256, 0 over, 0 split lines, deterministic. The real
numbers come from `math-chunk` and `measure_chunks.py` on a machine that has the tokenizer.

## Re-ingesting the math course
`data\math\rebuild_math_index.bat` runs: `math-chunk` (real tokenizer, stops if any chunk is over 256), a copy backup of
`data\chroma_db`, `delete-course math`, `ingest math ... --chunking-profile math`, then `measure_chunks.py`.
Only the course `math` is touched; the default profile stays available.

## Limitations
- The 0% result is proven only where the real tokenizer is available (the unit tests use stand-in counters; one test uses
  the real tokenizer when it can be loaded and is skipped otherwise).
- Most formula lines still need Vision, so most chunks are `requires_vision`; retrieval must use `chunk_status`.
- The spoken rendering is French only and rule based; it is extra searchable text, not a verified transcription.
- No overlap between chunks; context comes from the header.
- Retrieval quality is not evaluated yet (Phase 6).
