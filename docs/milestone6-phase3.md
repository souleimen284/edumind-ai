# Milestone 6, Phase 3: structured math content

Status: implemented, local commit only. Vision stays optional and unvalidated (Phase 2 is not declared complete).

## What it does
`python -m edumind math-structure "<pdf>" [--pages 170-190] [--output file.jsonl]` reads the PDF geometry and the
native Phase 2 extraction and writes one JSON line per **block**. It makes no API call and loads no embeddings.
Default output: `data/math/<pdf>.structure.jsonl`.

A block is one Activité, Définition, Théorème, Propriété, Corollaire, Exemple, Exercice, Remarque, Application,
Méthode, Notation, Vocabulaire, Solution, Retenons or Commentaire, one in-chapter heading, or the plain text that
precedes the first marker. Fields: `block_id`, `block_type`, `label`, `number`, `chapter_number`, `chapter_title`,
`chapter_title_printed`, `section`, `pages`, `printed_pages`, `text`, `items` (the Phase 2 items inside the block,
with their status and reasons), `status`, `status_counts`, `reasons`, `context_before`, `context_after`,
`related_block_ids`, `linked_by`, `bboxes`.

## How structure is found (all from PDF geometry)
- **Banner**: text above y = 60 pt gives chapter number, chapter title and section (cours, résumé du cours,
  activités préliminaires, exercices, aperçu historique, avec l'ordinateur); the printed page number is read below y = 700.
- **Chapter opening pages** (no banner, large title equal to the next page's chapter title) belong to the chapter they open.
- **Block markers**: bold 11-13.5 pt lines that start with a known label; bold 12 pt digits in the left or right
  margin inside exercise and preliminary-activity sections are exercise numbers; bold 18 pt or larger lines are headings.
- **Reading order**: top to bottom on single-column pages; left column before right column inside full-width bands on
  pages detected as two-column (long text lines starting in both halves). A marker sorts before body text on its row.
- **Blocks continue across pages** while chapter and section do not change.
- **Items to blocks**: each Phase 2 item goes to the line it overlaps most (nearest line within 30 pt otherwise). Items
  without a position are never attached to a guessed block.

## Reliability rule
**A block is only as reliable as its weakest item.** `status` is `no_math` (no items), `reliable`, `uncertain` or
`requires_vision`. Items from a Vision page are never reported reliable here (`vision_unvalidated`).
`status_counts` and each item's own status stay available, because a non-reliable block still contains reliable lines.

## Linkage and context (heuristics)
- `related_block_ids`: for an activity, exercise, example, solution or application, up to 3 concept blocks (definition,
  theorem, property, corollary, method, notation) of the same chapter at most one page away, nearest first.
  `linked_by` is `proximity`; this is not a semantic link.
- `context_before` / `context_after`: up to 300 characters of the neighbouring blocks in the same chapter.

## Whole-book result (392 pages)
1,231 blocks; 16 chapters (4 parts: analysis 1-9, complex numbers 1-2, geometry 3-4, probability and statistics 5-7);
only pages 1-6 (front matter) have no chapter. Two runs are byte-identical. 11,547 of 11,564 Phase 2 items sit in a
block (17 are in the banner or margin).

| block type | count |
|---|---|
| activity | 432 |
| exercise | 328 |
| heading | 223 |
| theorem / definition / property | 58 / 34 / 23 |
| other (example, remark, solution, ...) | rest |

Block status: 44 reliable, 44 uncertain, 884 requires_vision, 259 no_math. Of 972 blocks that contain math, only 44
are fully reliable, while 1,116 items are reliable; 1,032 of those reliable items sit in blocks that are not fully
reliable. Retrieval must use item-level status as well as block status.

## Known limitations
- Only 44 of 972 math blocks are fully reliable; the rest need Vision (unvalidated) or have uncertain items.
- The book prints a different banner title on p363 ('Probabilités'); the chapter title is smoothed to the neighbours'
  and the printed title is kept in `chapter_title_printed`.
- Block text is the page text as the PDF reader sees it, including formula fragments; use `items` for formulas.
- Reading order inside two-column pages with sidebars is a heuristic; mixed layouts can misplace a short fragment.
- `related_block_ids` is proximity, not understanding.
