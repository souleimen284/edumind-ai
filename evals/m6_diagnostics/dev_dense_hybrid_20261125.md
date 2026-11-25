| config | factor | hit@1 | hit@5 | hit@10 | MRR | nDCG@5 | chapter@5 | dup@5 | better/worse | ms/q |
|---|---|---|---|---|---|---|---|---|---|---|
| B0_baseline | baseline | 0.30 | 0.60 | 0.80 | 0.438 | 0.366 | 0.90 | 0.08 | 0/0 | 18.72 |
| H1_pool30 | H1 candidate pool | 0.20 | 0.60 | 0.70 | 0.318 | 0.359 | 1.00 | 0.20 | 2/3 | 18.79 |
| H1_pool50 | H1 candidate pool | 0.20 | 0.50 | 0.80 | 0.323 | 0.335 | 0.90 | 0.20 | 2/3 | 18.88 |
| H1_pool100 | H1 candidate pool | 0.20 | 0.50 | 0.70 | 0.309 | 0.335 | 0.90 | 0.20 | 2/3 | 19.05 |
| H1_rrf10_pool30 | H1/H2 fusion constant | 0.20 | 0.60 | 0.80 | 0.367 | 0.382 | 0.90 | 0.14 | 2/3 | 19.78 |
| H1_rrf30_pool30 | H1/H2 fusion constant | 0.20 | 0.60 | 0.70 | 0.326 | 0.366 | 1.00 | 0.20 | 2/3 | 18.79 |
| H1_rrf100_pool30 | H1/H2 fusion constant | 0.20 | 0.60 | 0.70 | 0.318 | 0.359 | 1.00 | 0.22 | 2/3 | 18.8 |
| H2_dense_only | H2 complementarity | 0.00 | 0.40 | 0.60 | 0.159 | 0.158 | 0.70 | 0.06 | 2/6 | 13.6 |
| H2_bm25_only | H2 complementarity | 0.60 | 0.60 | 0.60 | 0.600 | 0.495 | 0.90 | 0.08 | 3/2 | 3.75 |
| H3_no_header_dense | H3 header influence | 0.10 | 0.60 | 0.60 | 0.300 | 0.370 | 0.80 | 0.04 | 2/5 | 18.83 |
| H3_no_header_both | H3 header influence | 0.20 | 0.60 | 0.60 | 0.367 | 0.412 | 0.80 | 0.06 | 2/4 | 18.57 |
| H4_dedup_post | H4 duplicate pages | 0.30 | 0.60 | 0.80 | 0.450 | 0.373 | 0.90 | 0.00 | 2/0 | 18.86 |
| H4_dedup_pre_pool30 | H4 duplicate pages | 0.20 | 0.70 | 0.80 | 0.378 | 0.429 | 1.00 | 0.00 | 3/3 | 19.09 |
| H5_hyphen_repaired | H5 hyphenation | 0.30 | 0.60 | 0.80 | 0.438 | 0.390 | 1.00 | 0.10 | 0/0 | 19.2 |
| H5_accent_folded_bm25 | H5 normalisation | 0.20 | 0.60 | 0.80 | 0.367 | 0.317 | 0.90 | 0.08 | 1/2 | 19.08 |
| H6_multi_minilm_dense | H6 embedder | 0.20 | 0.60 | 0.70 | 0.338 | 0.385 | 0.80 | 0.06 | 6/4 | 24.36 |
| H6_multi_minilm_hybrid | H6 embedder | 0.30 | 0.60 | 0.90 | 0.498 | 0.448 | 1.00 | 0.08 | 5/3 | 29.75 |
| H6_e5_small_dense | H6 embedder | 0.20 | 0.40 | 0.70 | 0.324 | 0.331 | 0.90 | 0.10 | 2/3 | 25.51 |
| H6_e5_small_hybrid | H6 embedder | 0.40 | 0.70 | 0.70 | 0.520 | 0.587 | 0.90 | 0.10 | 3/1 | 31.01 |
| C1_pool30_dedup | combo | 0.20 | 0.70 | 0.70 | 0.332 | 0.374 | 1.00 | 0.00 | 3/3 | 18.79 |
| C2_pool30_dedup_noheader | combo | 0.10 | 0.60 | 0.70 | 0.290 | 0.290 | 0.80 | 0.00 | 2/5 | 18.73 |
| C3_multi_minilm_pool30_dedup | combo | 0.40 | 0.80 | 0.90 | 0.583 | 0.626 | 0.90 | 0.00 | 6/1 | 29.83 |
| C3_e5_small_pool30_dedup | combo | 0.30 | 0.80 | 0.80 | 0.533 | 0.611 | 0.90 | 0.00 | 4/0 | 30.66 |
