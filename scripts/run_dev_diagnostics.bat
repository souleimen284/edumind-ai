@echo off
REM Dev-only retrieval diagnostics (10 dev questions). Needs the model downloads (internet) and sentence-transformers.
REM Reads data\math\math_bac_technique_book.chunks.jsonl (exported by: python -m edumind math-chunk ...).
REM Does NOT touch data\chroma_db, the backup, the config or the sealed test file.
cd /d "%~dp0\.."
set OMP_NUM_THREADS=1
set MKL_NUM_THREADS=1
python -m edumind.math.dev_diagnostics
echo.
echo Results are in data\math\diag\ . Send the .md table and the .json file to Claude.
pause
