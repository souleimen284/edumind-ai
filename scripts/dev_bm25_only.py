"""BM25-only dev diagnostics (no embedding model needed). Reads only the 10 dev questions.
Run from the repo root: python scripts/dev_bm25_only.py"""
import sys; sys.path.insert(0,'src')
from pathlib import Path
from edumind.math import dev_diagnostics as dd
q=dd.load_dev_questions(Path('evals/math_paraphrase_v2/dev.json'))
chunks=dd.load_chunks(Path('data/math/math_bac_technique_book.chunks.jsonl'))
pages=[c['metadata']['page_number'] for c in chunks]
variants={('as_indexed',False),('no_header',False),('hyphen_repaired',False),('as_indexed',True),('no_header_hyphen_repaired',True)}
bm=dd.build_bm25(chunks,variants)
import json
out={}
for (tv,fold),b in bm.items():
    for dedup in (False,True):
        rows=[]
        for x in q:
            r=dd.bm25_ranking(x['question'],b,fold,len(pages))
            if dedup: r=dd.dedup_pages(r,pages)
            rows.append(dd.question_row(r[:10],pages,x['gold']['primary_pages'],x['gold']['gold_chapters']))
        out[f"bm25 text={tv} fold={fold} dedup={dedup}"]=dd.aggregate(rows)
for k,v in out.items(): print(k, {a:v[a] for a in ('hit@1','hit@5','hit@10','mrr','chapter_hit@5','dup_page_share@5')})
