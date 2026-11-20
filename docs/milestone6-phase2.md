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

## Reliability redesign (character-level reconstruction)
Baseline for comparison: commit `4460f51`. Changes are confined to `src/edumind/math/` (M1-M5 untouched).

**Three outcomes** (`ItemStatus`): `reliable` needs positive evidence (`evidence` lists it: glyph order by ink
extents, no foreign glyph inside, no unresolved bar/graphic); `uncertain` = content may be missing/corrupted;
`requires_vision` = native extraction cannot rebuild the structure (reasons: private math font, structural
glyph, fraction/radical bar, unresolved overline, vector graphic, ambiguous limit owner). `PageExtraction.vision_regions`
holds only the bounding boxes of non-reliable items, so uncertainty stays local.

**Six improvements:** (1) text rebuilt per character (rawdict) instead of per span, interleaved foreign glyphs split
spans; (2) scripts detected relative to the local base run (size ratio, baseline offset, nearest base, ambiguity check);
(3) integral/summation bounds grouped (bound size <= 0.6x operator); (4) overlines resolved natively only when the
bar's ink extent covers whole glyphs exactly, otherwise `overline_unresolved`; arrows (private font) go to vision;
(5) bounding-box neighbour propagation (`adjacent_uncertain`), orphan glyphs nested in another segment, and a line
continuing after a fraction/radical part; (6) `In` -> `ln` only with a relation sign and a math argument,
every change recorded in `normalizations`, original in `raw_text`; ambiguous `In` stays as read and is `uncertain`.

**Existing assertions changed for the three-outcome spec (7):** 4 in `test_math_native.py` and 3 in
`test_math_native_reliability.py` now expect `REQUIRES_VISION` / "not reliable" where they expected `UNCERTAIN`.
No safety check was removed.

**Known faithful source artifacts (kept as read):** p292 `R^{2,.}`, p83 gap, p175 stray dot under `+`.

## Adjacency refinement (ink extents, fragment ownership, no second-order propagation)
Baseline for comparison: `ad87ad6`. Text extraction is unchanged for all 11,564 items; only the status of items whose
sole reason was `adjacent_uncertain` can change.

- **Ink extents:** neighbour gaps are measured between estimated glyph ink (cap height / x-height / baseline, descenders only
  when a descender glyph is present). Brackets, big operators, Symbol and private-font glyphs keep their whole font box
  (their ink is not predictable). Overlapping font boxes of consecutive lines no longer count as contact.
- **Running-text size:** the "small neighbour" test uses the size of the running text, not an enlarged bracket in the same line.
- **Ownership:** a fraction piece belongs to the row its bar crosses (so `; a = 1` after `(2x-3)/(x+4)` stays uncertain, the
  previous or next line's fraction does not); other fragments (limits, indices, orphan scripts) belong to the nearest full
  text segment, a tie keeps them. Any other reason (private font, blank gap, structural glyph...) is never reassigned.
- **No second-order propagation:** an item uncertain only because a stroke runs beside it (`bar_adjacent`) no longer makes
  its own neighbours uncertain. Hard reasons still propagate.
- **Overline typed as underscores** (p235) stays a first-order neighbour glyph, like arrows.
- **Known limits:** a fraction in the other column of a two-column layout, on the same row, still makes a line uncertain
  (p94, p168); private-font and bracket glyphs stay conservative; no space is emitted after a superscript (`f^{-1}la`).
