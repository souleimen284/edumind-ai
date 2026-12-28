# EduMind AI — Milestones 1 to 5

Milestone 1 provides a local, persistent searchable knowledge base for university course PDFs. It extracts page text with PyMuPDF, cleans it conservatively, splits it into token-aware LangChain documents, embeds chunks locally with `sentence-transformers/all-MiniLM-L6-v2`, and stores them in ChromaDB.

## Run the web application

EduMind has a FastAPI backend (`src/edumind/api`) and a React + TypeScript + Vite + Tailwind frontend (`frontend/`).
Details, the endpoint table and known limits: [docs/frontend.md](docs/frontend.md).

**Prerequisites:** Python 3.10+ with the project installed (see Installation), Node.js 20+ with npm, a course already
ingested (`python -m edumind ingest ...`), and `GROQ_API_KEY` set in your environment or a local `.env` (never in the frontend; see [docs/llm-providers.md](docs/llm-providers.md)).

Open two PowerShell windows, both starting in the repository folder.

```powershell
# Window 1: backend (must run from the repository folder: the index path data/chroma_db is relative)
python -m edumind.api                      # http://127.0.0.1:8000  (API docs: /docs)

# Window 2: frontend
cd frontend
npm install                                # first time only
npm run dev                                # http://localhost:5173
```

Open http://localhost:5173. The browser calls `/api/...`; Vite forwards it to the backend, so no CORS setup is needed.
Screens: **AI Tutor** (chat, suggested questions for the selected course, KaTeX math, sources that open the book at the cited page, course selector), **Courses** (upload a PDF to create or extend a course; uploads are saved under `data/uploads/`, indexed in the background, no restart needed), **Quiz Center** (generate, answer, ask for hints,
backend grading and feedback), **Mistakes** (notebook of wrong answers to try again), **Learning** (day-by-day week, score curve, practice calendar, chapters, mastery, recommendations), **History** and **Developer**
(API status, raw payloads, call timings).

| Variable | Where | Purpose |
|---|---|---|
| `GROQ_API_KEY` | backend environment or `.env` | Groq access (default LLM); the browser never sees it |
| `LLM_PROVIDER` / `LLM_MODEL` | backend environment | `groq` + `openai/gpt-oss-120b` by default; `gemini` + `GEMINI_API_KEY` to switch back |
| `EDUMIND_BACKEND_URL` | `frontend/.env` (optional) | Where the Vite proxy forwards `/api` (default `http://127.0.0.1:8000`) |
| `VITE_API_BASE_URL` | `frontend/.env` (optional) | Call the backend directly instead of via the proxy (then set `EDUMIND_CORS_ORIGINS`) |
| `EDUMIND_CORS_ORIGINS` | backend environment (optional) | Comma-separated browser origins allowed to call the API; unset means no CORS headers |

Frontend checks (from `frontend/`): `npm run typecheck`, `npm run lint`, `npm test`, `npm run build`.
Backend checks (from the repository folder): `python -m pytest -q`.

## Milestone 1 architecture

`PDFLoader` -> `clean_text` -> `DocumentChunker` -> `SentenceTransformerEmbeddings` -> `ChromaKnowledgeBase`

Each chunk retains `course_id`, source filename, page number, and a per-page chunk index. Chroma collections are organized by course and persisted under `data/chroma_db` by default. A content-and-metadata fingerprint makes repeated ingestion of the same chunks a no-op.

## Installation

Python 3.11 or newer is required. The first embedding operation downloads the model from Hugging Face and then uses it locally; no API key or paid service is required.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
pip install -e .
```

Copy `.env.example` to `.env` if you want to document local settings. Configuration is read from environment variables:

`EDUMIND_EMBEDDING_MODEL`, `EDUMIND_CHUNK_SIZE`, `EDUMIND_CHUNK_OVERLAP`, `EDUMIND_CHROMA_DIR`, `EDUMIND_TOP_K`, `EDUMIND_RRF_CONSTANT`, `EDUMIND_LLM_PROVIDER`, `EDUMIND_LLM_MODEL`, `EDUMIND_RERANKER_ENABLED`, `EDUMIND_RERANKER_MODEL`, and `EDUMIND_SAMPLE_DATA_DIR`.

## Milestone 2 architecture

Milestone 2 adds:

`Question -> Dense Chroma + BM25 -> Reciprocal Rank Fusion -> optional reranker -> context -> configurable LLM -> validated response`

BM25 is rebuilt from the course chunks already stored in ChromaDB, so it does not maintain a second source of document content. RRF uses a configurable constant (60 by default) and stable chunk metadata/content keys for deduplication. The default LLM provider is Groq (`openai/gpt-oss-120b` through `langchain-groq`); Gemini remains available with `LLM_PROVIDER=gemini` (see `docs/llm-providers.md`). Set the key locally and never commit it. The optional cross-encoder reranker downloads `cross-encoder/ms-marco-MiniLM-L-6-v2` and is not enabled by the default CLI.

## Ingest, search, and ask

From the project root:

```powershell
python -m edumind ingest math "data\sample_courses\math_bac technique_book.pdf"
python -m edumind search math "How are derivatives calculated?" --top-k 5
python -m edumind ask --course-id math --question "Explain derivatives" --top-k 5
```

The output includes the retrieved text, source filename, original PDF page number, and a cosine-distance-derived relevance score. Re-running the same ingest command does not add duplicate chunks. To rebuild a course:

```powershell
python -m edumind delete-course math
```

The same commands work through the installed `edumind` console script.

The `ask` command returns JSON containing the generated answer, citations taken from retrieved chunks, and an `insufficient_context` flag. It requires the active provider's key (`GROQ_API_KEY` by default). Missing keys and provider failures are reported explicitly; no fake answer is generated.

## Tests

```powershell
pip install pytest
python -m pytest
```

The automated tests use temporary ChromaDB directories and deterministic fake embeddings, so they do not download the Sentence Transformers model. For a manual end-to-end test with the real model, run the ingest and search commands above.

The manual integration flow is:

1. Run `python -m edumind ingest <course-id> <pdf-path>` with an empty or temporary `EDUMIND_CHROMA_DIR`.
2. Restart the Python process.
3. Run `python -m edumind search <course-id> "<natural-language question>"`.
4. Confirm that results contain the expected text, source filename, page number, and score.

## Evaluation

`edumind.evaluation.metrics` provides Recall@K and MRR helpers. The sample dataset in `edumind.evaluation.dataset` is a starter question set; questions must be labeled with stable chunk keys before metrics are meaningful. The project does not claim retrieval or answer accuracy from the starter set alone.

## Milestone 3 conversational tutor

Milestone 3 adds a single LangGraph state machine on top of the existing hybrid RAG:

```text
new message
    |
    v
intent classification
    |-- GENERAL ----------------------> general response
    |
    v
question contextualization
    |
    v
existing hybrid retrieval
    |
    v
grounded answer + citations
```

The graph state uses LangChain message reducers, so each invocation supplies only the new student message while the SQLite checkpointer restores prior messages for the same `thread_id`. Conversation histories are isolated by UUID thread IDs and persist in `conversations.sqlite` beside the Chroma directory. This is short-term conversation memory, not long-term learning progress memory.

Install the additional dependencies:

```powershell
pip install -r requirements.txt
pip install -e .
```

Start the API:

```powershell
python -m edumind.api
```

The API requires the configured LLM provider (Groq by default, `GROQ_API_KEY`) for tutor answers. Available endpoints:

```powershell
curl.exe -X POST http://127.0.0.1:8000/conversations `
  -H "Content-Type: application/json" `
  -d "{\"course_id\":\"math\"}"

curl.exe -X POST http://127.0.0.1:8000/conversations/<conversation-id>/messages `
  -H "Content-Type: application/json" `
  -d "{\"course_id\":\"math\",\"message\":\"Explain derivatives\"}"

curl.exe http://127.0.0.1:8000/conversations/<conversation-id>/history
curl.exe -X DELETE http://127.0.0.1:8000/conversations/<conversation-id>
```

Send later messages with the same conversation ID and the graph will resolve follow-ups such as “Give me an example” using the persisted history. The API returns the answer, source page citations, and the `insufficient_context` flag.

## Current limitations and future milestones

## Milestone 4 learning features

Milestone 4 adds SQLAlchemy/SQLite persistence for quizzes, quiz questions, student answers, and per-topic progress. This development version uses an explicit `student_id` in requests because no authentication system existed in earlier milestones. Every quiz read and submission checks ownership, and expected answers are never included in the student-facing quiz response.

Generate a quiz from retrieved course content:

```powershell
curl.exe -X POST http://127.0.0.1:8000/quizzes/generate `
  -H "Content-Type: application/json" `
  -d "{\"student_id\":\"student-1\",\"course_id\":\"math\",\"topic\":\"derivatives\",\"difficulty\":\"easy\",\"question_count\":5,\"question_types\":[\"mcq\",\"true_false\"]}"
```

Retrieve a quiz:

```powershell
curl.exe "http://127.0.0.1:8000/quizzes/<quiz-id>?student_id=student-1"
```

Submit answers:

```powershell
curl.exe -X POST http://127.0.0.1:8000/quizzes/<quiz-id>/submit `
  -H "Content-Type: application/json" `
  -d "{\"student_id\":\"student-1\",\"answers\":{\"<question-id>\":\"Tangent slope\"}}"
```

View progress and recommendations:

```powershell
curl.exe http://127.0.0.1:8000/students/student-1/progress
curl.exe http://127.0.0.1:8000/students/student-1/progress/math
curl.exe http://127.0.0.1:8000/students/student-1/recommendations
```

MCQ and true/false grading is deterministic. Short answers use the configured LLM with a 0–10 rubric. Topic mastery is calculated from accumulated earned and possible points and stored uniquely per student/course/topic.

The learning database defaults to `data/chroma_db/learning.sqlite` and can be changed with `EDUMIND_QUIZ_DATABASE`. `EDUMIND_PASSING_THRESHOLD` is configurable for future policy use.

Milestone 4 does not include OCR for scanned PDFs, MCP integrations, calendar scheduling, authentication, frontend functionality, or long-term student memory. Because authentication is not yet present, do not expose this development API to untrusted users. Gemini requires an external API key and network access. Milestone 5 (below) builds on these learning features.

## Milestone 5 adaptive learning engine

EduMind now tracks each student's learning journey and adapts to it. Everything is derived from the quiz answers already stored in SQLite (no schema changes):

- **Learning profile** per student: topic mastery, quiz history over time, weaknesses, missed concepts.
- **Mastery**: a transparent recency-weighted score (recent quizzes count more, a 50% prior keeps tiny samples from looking extreme). Under 3 answers a topic is `insufficient_data`.
- **Weakness detection**: `consistently_low`, `regressing`, `improving`, `repeated_mistakes`, `isolated_mistakes`, `single_mistake`. Trends need at least 2 quizzes and 5 answers, so one or two answers never make a student "consistently weak".
- **Adaptive difficulty**: quizzes follow mastery (weak/new: easy, developing: medium, strong: hard) unless `difficulty` is given explicitly.
- **Recommendations** grounded in the student's results, with the evidence, a ready-made targeted-quiz request, and course pages from hybrid RAG.
- **LangGraph tutor**: pass an optional `student_id` and the tutor adapts its explanation style (foundational / standard / advanced) and answers "How am I doing?", "What should I review?", "Give me a quiz on limits" and "Explain my wrong answer" from stored data. Without `student_id` nothing changes.

```powershell
curl.exe "http://127.0.0.1:8000/students/student-1/profile?course_id=math"
curl.exe "http://127.0.0.1:8000/students/student-1/recommendations?course_id=math&limit=5"
curl.exe -X POST http://127.0.0.1:8000/conversations/<conversation-id>/messages `
  -H "Content-Type: application/json" `
  -d "{\"course_id\":\"math\",\"message\":\"Explain derivatives\",\"student_id\":\"student-1\"}"
```

Try it offline, with no API key (a scripted LLM stands in for Gemini; the learning logic is the real code):

```powershell
python scripts\demo_adaptive.py
```

Full documentation of the architecture, rules, API, configuration and tests: [`docs/milestone5.md`](docs/milestone5.md). Real example profiles, recommendations and adapted tutor behavior: `docs/examples/`.

Behavior changes from Milestone 4: one correct answer is now `insufficient_data` rather than `strong`, and quiz `difficulty` defaults to adaptive instead of `medium`. Authentication is still not implemented, so do not expose this development API to untrusted users.


## Milestone 6: mathematical RAG (status and commands)

Milestone 6 is **not complete**: the second annotation, a real Gemini Vision check and the dense dev diagnostics need you (see `docs/milestone6-final.md`, sections 1, 6, 7). Implemented: native formula extraction, structured math blocks, math-aware chunking, math-aware tutoring (typed context with page citations and honest notes, validated quizzes, equivalence-aware grading), an offline audit, dev-only diagnostics and a protocol-guarded sealed evaluation. Math mode activates only for chunks indexed with the math profile; other courses behave as before.

```powershell
python -m pytest -q
python scripts/audit_m6_artifacts.py
.\scripts\run_dev_diagnostics.bat
```
- Guardrails layer: see [docs/guardrails.md](docs/guardrails.md).
