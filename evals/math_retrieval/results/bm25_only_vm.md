# Math retrieval evaluation: old index vs new index

Run: 2026-11-24 00:14 UTC - code commit `5f4fba40ca` - gold SHA-256 `feace3df3d88d8dc` - 24 questions - top 10 chunks per query - retrieval only, no LLM/API calls.
Index sizes (chunks): old 435, new 1650. Production index and backup unchanged by the run: **True**.

A = old index + default BM25; B = new index + default BM25; C = new index + math BM25 tokenizer. A hit means a retrieved chunk's page is one of the question's gold pages.

## Overall - bm25

| Config | Hit@1 | Hit@3 | Hit@5 | Hit@10 | MRR | nDCG@5 | Page recall@10 | Hit@5 (+-1 page) | Latency median (ms) |
|---|---|---|---|---|---|---|---|---|---|
| A | 33% | 71% | 83% | 92% | 0.547 | 0.490 | 73% | 88% | 64 |
| B | 38% | 71% | 79% | 79% | 0.553 | 0.342 | 61% | 88% | 254 |
| C | 42% | 71% | 79% | 83% | 0.565 | 0.345 | 62% | 88% | 254 |

## By question category - bm25 (Hit@5 / MRR)

| Category | n | A | B | C |
|---|---|---|---|---|
| definition | 4 | 100% / 0.75 | 75% / 0.75 | 75% / 0.75 |
| theorem | 4 | 75% / 0.42 | 75% / 0.50 | 75% / 0.46 |
| formula_lookup | 4 | 75% / 0.60 | 100% / 0.52 | 100% / 0.52 |
| method | 4 | 100% / 0.49 | 75% / 0.50 | 75% / 0.61 |
| paraphrase | 4 | 75% / 0.38 | 75% / 0.42 | 75% / 0.42 |
| probability | 4 | 75% / 0.65 | 75% / 0.62 | 75% / 0.62 |

## Paired comparison (question by question)

| Comparison | Metric | better | worse | same | sign test p |
|---|---|---|---|---|---|
| B_vs_A/bm25 | hit@5 | 1 | 2 | 21 | 1.000 |
| B_vs_A/bm25 | mrr | 7 | 7 | 10 | 1.000 |
| C_vs_B/bm25 | hit@5 | 0 | 0 | 24 | 1.000 |
| C_vs_B/bm25 | mrr | 2 | 2 | 20 | 1.000 |
| C_vs_A/bm25 | hit@5 | 1 | 2 | 21 | 1.000 |
| C_vs_A/bm25 | mrr | 6 | 7 | 11 | 1.000 |

## What the top-5 chunks look like

| Config / mode | Median words | Median word pieces | Chunk status mix in top 5 |
|---|---|---|---|
| A/bm25 | 386 | n/a | n/a 100% |
| B/bm25 | 126 | n/a | no_math 20%, reliable 8%, requires_vision 69%, uncertain 2% |
| C/bm25 | 126 | n/a | no_math 19%, reliable 8%, requires_vision 69%, uncertain 3% |

## Questions with no hit in the top 10 (bm25)

- A: T3, V1
- B: D1, T3, E4, V1, P3
- C: D1, T3, V1, P3
