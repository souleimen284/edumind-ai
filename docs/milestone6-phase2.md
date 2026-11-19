# Milestone 6, Phase 2: formula extraction

Package: `src/edumind/math/`. Nothing in M1-M5 behaviour changed (the only edits to existing
code are additive: `GeminiProvider.generate_with_image`, new optional `Settings` fields, and a
`math-extract` dispatch in `edumind.ingestion.cli`).

| Module | Role |
|---|---|
| `models.py` | `FormulaExtractor` interface, `PageExtraction`, `MathItem`, statuses |
| `native_extractor.py` | offline backend: span geometry -> scripts, big-operator limits, LaTeX; flags anything uncertain |
| `vision_extractor.py` | optional Gemini backend, per-page-image cache, JSON + LaTeX validation |
| `latex_validator.py` | dependency-free syntax validation (groups, commands, arity, environments) |
| `pipeline.py` | `--pages` parsing, representative sampling, dry-run report, vision budget (`apply_vision`) |
| `cli.py` | `math-extract` command |

## Design decisions
- **Never guess.** Native output is only turned into LaTeX when every glyph, script and operand was read
  from a trustworthy font. Private MathType glyphs are replaced by `⟦?⟧`; stacked fractions, big brackets,
  radicals (vector drawings), missing operands, ambiguous scripts and blank gaps make the item `uncertain`
  and the page `needs_vision`.
- **Native is the default; vision is opt-in** (`--vision-fallback` or `--backend vision`) and capped by
  `--max-vision-pages` (default 5, env `EDUMIND_MATH_VISION_MAX_PAGES`). A run that would exceed the cap
  is refused before any API call. `--dry-run` never calls the API and writes nothing.
- **Cache:** `data/math_cache/` keyed by PDF hash + page + rendered-image hash + model + prompt version.
  Cached pages cost nothing and do not count against the cap. Failures are never cached.
- **Old vs new:** every record keeps `original_text` (identical to what `PDFLoader` produces today).
- **Failures:** unreadable PDF / bad page -> `ExtractionError` (CLI exit 2); malformed model output,
  HTTP errors, invalid schema -> `vision_failed`, native flag kept, nothing invented.

## Known limits (measured on the sample book)
- Native can only clear 18 of 392 pages (15 clean, 3 `native_ok`); 374 (95%) need vision. Native is a
  detector plus a safe fallback for light notation, not a formula reader for this MathType book.
- `native_ok` means "no corruption signal detected", not proof of completeness (e.g. vector arrows drawn
  without a nearby thin bar can be lost). Compare samples with the rendered page.
- Vision accuracy is NOT yet measured; Phase 6 evaluates it against a hand-transcribed gold set.

## Reliability rules added after the page 188/242 review
- Scripts attach using the *ink* extent of the base (padding spaces ignored), and tall glyphs (integral/sum signs) group with their line.
- An item that has an uncertain neighbour on, above or below it (orphan script, overline glyph, fraction part, private glyph, incomplete integral) is downgraded to `uncertain` (`adjacent_uncertain`).
- New flags: `overline_glyph`, `missing_integrand`, `missing_operator`, `inter_element_gap` (a glyph is absent from the text layer), fractions detected per span (so pi over 2 inside an integral bound is caught).
- Known trade-off: roughly 1 in 7 flagged items on the checked pages had correct text (over-flagging); this is intentional.

## Commands (from the project root)
```
python -m pytest -q
python -m edumind math-extract "data/sample_courses/math_bac technique_book.pdf" --dry-run --sample 8
python -m edumind math-extract "data/sample_courses/math_bac technique_book.pdf" --pages 170-190
# vision (needs GEMINI_API_KEY); only after reviewing the dry run:
python -m edumind math-extract "data/sample_courses/math_bac technique_book.pdf" --vision-fallback --sample 5 --max-vision-pages 5
python scripts/check_embedder_limits.py --course-id <course_id>
```
