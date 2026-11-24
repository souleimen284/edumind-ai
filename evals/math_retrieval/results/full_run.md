# Math retrieval evaluation: old index vs new index

Run: 2026-11-24 00:19 UTC - code commit `645e35c512` - gold SHA-256 `feace3df3d88d8dc` - 24 questions - top 10 chunks per query - retrieval only, no LLM/API calls.
Index sizes (chunks): old 435, new 1650. Production index and backup unchanged by the run: **True**.

A = old index + default BM25; B = new index + default BM25; C = new index + math BM25 tokenizer. A hit means a retrieved chunk's page is one of the question's gold pages.

## Overall - hybrid

| Config | Hit@1 | Hit@3 | Hit@5 | Hit@10 | MRR | nDCG@5 | Page recall@10 | Hit@5 (+-1 page) | Latency median (ms) |
|---|---|---|---|---|---|---|---|---|---|
| A | 21% | 62% | 83% | 96% | 0.440 | 0.390 | 77% | 92% | 78 |
| B | 38% | 71% | 79% | 88% | 0.565 | 0.330 | 66% | 96% | 211 |
| C | 42% | 75% | 79% | 88% | 0.591 | 0.336 | 66% | 96% | 220 |

## Overall - bm25

| Config | Hit@1 | Hit@3 | Hit@5 | Hit@10 | MRR | nDCG@5 | Page recall@10 | Hit@5 (+-1 page) | Latency median (ms) |
|---|---|---|---|---|---|---|---|---|---|
| A | 33% | 71% | 83% | 92% | 0.547 | 0.490 | 73% | 88% | 62 |
| B | 38% | 71% | 79% | 79% | 0.553 | 0.342 | 61% | 88% | 190 |
| C | 42% | 71% | 79% | 83% | 0.565 | 0.345 | 62% | 88% | 194 |

## Overall - dense

| Config | Hit@1 | Hit@3 | Hit@5 | Hit@10 | MRR | nDCG@5 | Page recall@10 | Hit@5 (+-1 page) | Latency median (ms) |
|---|---|---|---|---|---|---|---|---|---|
| A | 17% | 33% | 38% | 79% | 0.309 | 0.196 | 56% | 88% | 17 |
| B | 38% | 54% | 71% | 75% | 0.489 | 0.284 | 57% | 92% | 17 |
| C | 38% | 54% | 71% | 75% | 0.489 | 0.284 | 57% | 92% | 16 |

## By question category - hybrid (Hit@5 / MRR)

| Category | n | A | B | C |
|---|---|---|---|---|
| definition | 4 | 100% / 0.52 | 75% / 0.50 | 75% / 0.50 |
| theorem | 4 | 100% / 0.71 | 100% / 1.00 | 100% / 1.00 |
| formula_lookup | 4 | 75% / 0.21 | 100% / 0.75 | 100% / 0.75 |
| method | 4 | 75% / 0.33 | 100% / 0.42 | 100% / 0.58 |
| paraphrase | 4 | 75% / 0.44 | 25% / 0.15 | 25% / 0.15 |
| probability | 4 | 75% / 0.44 | 75% / 0.56 | 75% / 0.56 |

## By question category - bm25 (Hit@5 / MRR)

| Category | n | A | B | C |
|---|---|---|---|---|
| definition | 4 | 100% / 0.75 | 75% / 0.75 | 75% / 0.75 |
| theorem | 4 | 75% / 0.42 | 75% / 0.50 | 75% / 0.46 |
| formula_lookup | 4 | 75% / 0.60 | 100% / 0.52 | 100% / 0.52 |
| method | 4 | 100% / 0.49 | 75% / 0.50 | 75% / 0.61 |
| paraphrase | 4 | 75% / 0.38 | 75% / 0.42 | 75% / 0.42 |
| probability | 4 | 75% / 0.65 | 75% / 0.62 | 75% / 0.62 |

## By question category - dense (Hit@5 / MRR)

| Category | n | A | B | C |
|---|---|---|---|---|
| definition | 4 | 50% / 0.38 | 75% / 0.60 | 75% / 0.60 |
| theorem | 4 | 75% / 0.78 | 100% / 0.88 | 100% / 0.88 |
| formula_lookup | 4 | 0% / 0.11 | 100% / 0.61 | 100% / 0.61 |
| method | 4 | 25% / 0.19 | 100% / 0.47 | 100% / 0.47 |
| paraphrase | 4 | 50% / 0.25 | 0% / 0.00 | 0% / 0.00 |
| probability | 4 | 25% / 0.16 | 50% / 0.38 | 50% / 0.38 |

## Paired comparison (question by question)

| Comparison | Metric | better | worse | same | sign test p |
|---|---|---|---|---|---|
| B_vs_A/hybrid | hit@5 | 2 | 3 | 19 | 1.000 |
| B_vs_A/hybrid | mrr | 10 | 8 | 6 | 0.815 |
| C_vs_B/hybrid | hit@5 | 0 | 0 | 24 | 1.000 |
| C_vs_B/hybrid | mrr | 2 | 0 | 22 | 0.500 |
| C_vs_A/hybrid | hit@5 | 2 | 3 | 19 | 1.000 |
| C_vs_A/hybrid | mrr | 11 | 7 | 6 | 0.481 |
| B_vs_A/bm25 | hit@5 | 1 | 2 | 21 | 1.000 |
| B_vs_A/bm25 | mrr | 7 | 7 | 10 | 1.000 |
| C_vs_B/bm25 | hit@5 | 0 | 0 | 24 | 1.000 |
| C_vs_B/bm25 | mrr | 2 | 2 | 20 | 1.000 |
| C_vs_A/bm25 | hit@5 | 1 | 2 | 21 | 1.000 |
| C_vs_A/bm25 | mrr | 6 | 7 | 11 | 1.000 |
| B_vs_A/dense | hit@5 | 11 | 3 | 10 | 0.057 |
| B_vs_A/dense | mrr | 13 | 7 | 4 | 0.263 |
| C_vs_B/dense | hit@5 | 0 | 0 | 24 | 1.000 |
| C_vs_B/dense | mrr | 0 | 0 | 24 | 1.000 |
| C_vs_A/dense | hit@5 | 11 | 3 | 10 | 0.057 |
| C_vs_A/dense | mrr | 13 | 7 | 4 | 0.263 |

## What the top-5 chunks look like

| Config / mode | Median words | Median word pieces | Chunk status mix in top 5 |
|---|---|---|---|
| A/hybrid | 362 | 583 | n/a 100% |
| A/bm25 | 386 | 612 | n/a 100% |
| A/dense | 348 | 574 | n/a 100% |
| B/hybrid | 82 | 156 | no_math 25%, reliable 5%, requires_vision 65%, uncertain 5% |
| B/bm25 | 126 | 224 | no_math 20%, reliable 8%, requires_vision 69%, uncertain 2% |
| B/dense | 74 | 134 | no_math 30%, reliable 3%, requires_vision 61%, uncertain 6% |
| C/hybrid | 85 | 163 | no_math 25%, reliable 5%, requires_vision 65%, uncertain 5% |
| C/bm25 | 126 | 226 | no_math 19%, reliable 8%, requires_vision 69%, uncertain 3% |
| C/dense | 74 | 134 | no_math 30%, reliable 3%, requires_vision 61%, uncertain 6% |

## Questions with no hit in the top 10 (hybrid)

- A: V1
- B: D1, V1, P3
- C: D1, V1, P3

## Questions with no hit in the top 10 (bm25)

- A: T3, V1
- B: D1, T3, E4, V1, P3
- C: D1, T3, V1, P3

## Questions with no hit in the top 10 (dense)

- A: D1, F1, E1, V1, V3
- B: V1, V2, V3, V4, P2, P3
- C: V1, V2, V3, V4, P2, P3
