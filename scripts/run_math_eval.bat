@echo off
rem Milestone 6: chunking reproducibility check + retrieval evaluation (old vs new index).
rem No Gemini calls. Reads the live index and the backup only through copies / read-only SQLite.
cd /d "%~dp0\.."
set PDF=data/sample_courses/math_bac technique_book.pdf
set OPENBLAS_NUM_THREADS=1
set OMP_NUM_THREADS=1
set TOKENIZERS_PARALLELISM=false
if not exist data\math\repro mkdir data\math\repro
echo ===== A. Regenerate the math chunks twice (separate files, live index untouched) =====
python -m edumind math-chunk "%PDF%" --output data\math\repro\run1.jsonl
python -m edumind math-chunk "%PDF%" --output data\math\repro\run2.jsonl
echo.
echo ===== B. Compare SHA-256 with the previous chunk file and with the chunk ids stored in the live index =====
python scripts\check_chunk_reproducibility.py --previous data\math\math_bac_technique_book.chunks.jsonl --runs data\math\repro\run1.jsonl data\math\repro\run2.jsonl --index data\chroma_db
echo.
echo ===== C. Retrieval evaluation: A old+BM25, B new+BM25, C new+math BM25 (hybrid, bm25, dense) =====
python -m edumind.math.retrieval_eval --name full_run
echo EXIT CODE: %errorlevel%
echo.
echo Done. Copy everything above and send it to Claude.
pause
