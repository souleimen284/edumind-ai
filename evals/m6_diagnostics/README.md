# Milestone 6 retrieval diagnostics and sealed evaluation

| File | Purpose |
|---|---|
| `dev_bm25_only.txt` | BM25-only dev diagnostics (10 dev questions), produced by `scripts/dev_bm25_only.py` |
| `candidates_declared.template.json` | template for the declaration of at most two candidates (copy to `candidates_declared.json`, edit, commit) |
| `second_annotation_process.md` | how the blind second annotation is run and compared |
| `sealed_runs.jsonl` | append-only log of sealed runs (created by the first sealed run) |

Order of work: second annotation done and documented -> dev diagnostics (`scripts\run_dev_diagnostics.bat`) -> declare at
most two candidates and commit the declaration -> one sealed run (`python -m edumind.math.sealed_eval`, refuses otherwise)
-> report; keep the baseline unless a candidate meets the practical criterion in `docs/milestone6-final.md`.
