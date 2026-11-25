# Dev diagnostics, dense and hybrid (run on the project owner's Windows machine, 2026-11-25)

Data: `dev_dense_hybrid_20261125.json` / `.md` (raw output of `scripts\run_dev_diagnostics.bat`). 10 dev questions only
(dev.json hash-verified, sealed file never loaded). 1,650 chunks exported from the live math index. One question = 0.10.
All 23 configurations were deterministic across repeated runs. Embedding time for 1,650 chunks: MiniLM 76-93 s,
multilingual MiniLM 102 s, e5-small 184 s. Max sequence length: MiniLM 256, multilingual MiniLM 128 (truncates chunks), e5-small 512.

## Per-question first-hit rank (primary gold pages; "-" = not in the top 10)
Q03 Q06 Q10 Q15 Q18 Q23 Q27 Q32 Q34 Q39 are the dev ids (Q03, Q23, Q39 are student-style).
See the json for the full grid. Key rows:

| config | Q03 | Q06 | Q10 | Q15 | Q18 | Q23 | Q27 | Q32 | Q34 | Q39 |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline hybrid (MiniLM, pool 10, k 60) | 8 | - | 4 | 3 | - | 6 | 1 | 2 | 1 | 1 |
| BM25 only | - | - | 1 | 1 | - | - | 1 | 1 | 1 | 1 |
| dense only (MiniLM) | 4 | - | 9 | - | - | 3 | 4 | - | 7 | 2 |
| C3 multilingual MiniLM, pool 30, page de-dup | 2 | - | 2 | 1 | 8 | 2 | 1 | 1 | 5 | 1 |
| C3 e5-small, pool 30, page de-dup | 2 | - | 2 | 2 | - | 3 | 1 | 2 | 1 | 1 |

## Observations (not conclusions)
1. BM25 alone has the best MRR (0.600) and Hit@1 (0.60) of the single retrievers; it finds Q10, Q15, Q32, Q34 at rank 1 but never finds Q03, Q06, Q18, Q23. Dense MiniLM alone is weak (MRR 0.159) but is the only one that finds the student-style Q03 and Q23. The two are complementary.
2. The production hybrid (MRR 0.438) is below BM25-only on this set: with a pool of 10, RRF pulls BM25's rank-1 hits down (Q10: 1 to 4, Q15: 1 to 3).
3. Larger candidate pools do not help (pool 30/50/100: MRR 0.31-0.32, Hit@1 0.20, duplicate-page share at 5 rises from 0.08 to 0.20). Fusion constant 10 helps slightly over 60 at pool 30 but stays below the baseline.
4. Page de-duplication after fusion: MRR 0.438 to 0.450, 2 questions better, 0 worse, duplicate share 0. Small but never harmful here.
5. Hyphenation repair changed no rank; accent folding in BM25 hurt (Hit@1 0.3 to 0.2).
6. Removing the chunk header lost Q03 and Q23 (student-style, found through the header's chapter words) and gave mixed changes elsewhere: not a clear win.
7. Multilingual MiniLM dense beats MiniLM dense (MRR 0.338 vs 0.159; finds Q18 and Q06 that MiniLM never finds) but loses Q15, Q34, Q39; its 128-token limit truncates every chunk longer than that. e5-small dense is not better than MiniLM; its cosine scores are compressed (probe: related 0.86 vs control 0.82), which is a known property and does not stop it working in rank fusion.
8. Best dev configurations were the predeclared combinations with a multilingual model: C3 multilingual MiniLM (Hit@5 0.80, Hit@10 0.90, MRR 0.583, nDCG@5 0.626; 6 questions better, 1 worse) and C3 e5-small (Hit@5 0.80, MRR 0.533, nDCG@5 0.611; 4 better, 0 worse).
9. Latency per query on this machine (includes query embedding): BM25 3.8 ms, MiniLM dense 13.6 ms, MiniLM hybrid 18.7 ms, multilingual/e5 hybrids 30-31 ms.

## Limits
10 questions: Hit@5 0.6 to 0.8 is two questions. A 6-to-1 win/loss split has a two-sided sign-test p of 0.125 and 4-to-0 also 0.125, so neither is statistically significant; Wilson 95% interval for 8/10 is about 0.49-0.94. The best configuration was picked out of 23, so its dev score is optimistic (winner's curse). Q06 (inequality of finite increments) is found by almost nothing and Q18 only by the multilingual model.

## Proposed candidates (proposal only, selected from dev evidence; NOT declared, nothing run on the sealed set)
1. `C3_multi_minilm_pool30_dedup`: highest dev MRR and nDCG, only configuration that retrieves Q18; risk: 128-token truncation.
2. `C3_e5_small_pool30_dedup`: no dev regression (4 better, 0 worse), different model family, 512-token limit.
Adopting either would require re-embedding the index with a new model (about 2-3 minutes, 470 MB model, about 1.6x latency) and the project owner's approval; both would only be evaluated in memory on the sealed set.
