# EduMind web application

Frontend in `frontend/` (React 19, TypeScript, Vite, Tailwind CSS 4, react-markdown + KaTeX, Vitest). It uses the
existing FastAPI backend unchanged except for one opt-in setting (`EDUMIND_CORS_ORIGINS`, off by default).

## Architecture

```
browser ── /api/* ──> Vite dev/preview proxy ──> FastAPI (src/edumind/api) ──> LangGraph tutor, QuizService, SQLite, Chroma
```

| Path | Role |
|---|---|
| `frontend/src/lib/api.ts` | The only place that calls the backend: base URL, JSON/UTF-8, timeouts, error classes, call recording |
| `frontend/src/lib/types.ts` | TypeScript shapes of the real responses |
| `frontend/src/lib/callLog.ts` | Request/response/timing log shown in the Developer panel |
| `frontend/src/lib/storage.ts` | localStorage: settings and the conversation ids created in this browser |
| `frontend/src/state/AppState.tsx` | Conversation state, sending, retry, history loading |
| `frontend/src/components/Markdown.tsx` | Markdown + KaTeX renderer (invalid LaTeX is displayed, never thrown) |
| `frontend/src/pages/*` | Tutor, Courses, Quiz, Dashboard, History, DevPanel |
| `tests/e2e_stub_backend.py` | Real FastAPI app with a scripted retriever and LLM, for integration tests only |

## Backend endpoints used

| Endpoint | Used for |
|---|---|
| `POST /conversations` | create a conversation for a course |
| `POST /conversations/{id}/messages` | send a message (`course_id`, `message`, optional `student_id`) |
| `GET /conversations/{id}/history` | open a past conversation (role and text only) |
| `DELETE /conversations/{id}` | delete a conversation |
| `POST /quizzes/generate`, `GET /quizzes/{id}`, `POST /quizzes/{id}/submit`, `GET /quizzes/{id}/results`, `GET /quizzes` | the whole quiz flow; grading is done by the backend |
| `GET /students/{id}/profile`, `GET /students/{id}/recommendations` | Learning dashboard |
| `GET /students` | every student with their name and quiz counts, for the student picker (Learning, Quiz Center, Mistakes). There is no login: anyone using the app can see every student |
| `POST /students` | add a student (`{"name"}`, 1–80 characters); the id is made from the name. 409 when the name is already in the list |
| `POST /students/{id}/study` | lesson on a weak topic (`{"course_id", "topic"}`): key ideas, own mistakes corrected, example, memory cards. Saved in `study_lessons` until new answers arrive (`learning/study.py`) |
| `GET /students/{id}/report?course_id=` | Learning page, progress over time: dated quiz results (UTC; the browser groups them by local day), fixed mistakes, and for one course its chapters with the ones to learn next |
| `GET /courses` | list indexed courses (id, passages, files, pages) |
| `POST /courses?course_id=&filename=&chunking_profile=&append=` | add a course: the PDF is the raw request body (`Content-Type: application/pdf`); answers 202 with a job, indexing runs in the background. 400 bad id/not a PDF, 409 course exists (needs `append=true`), 413 over `EDUMIND_MAX_UPLOAD_MB` (default 100) |
| `GET /courses/{id}/pages/{n}?filename=` | one page of the course PDF as a PNG (`X-Page-Count` header). Only files indexed in that course, found in `data/uploads/<course>/` or `data/sample_courses/`; 404 otherwise |
| `GET /courses/{id}/suggestions` | three example questions about the course |
| `POST /quizzes/{id}/questions/{question_id}/hint` | next hint (`{"student_id"}` → `hints`, `remaining`); 409 once submitted, 502 model failure |
| `GET /students/{id}/mistakes?course_id=` | mistake notebook: every wrong quiz answer, with the correct answer, explanation and retry state |
| `POST /students/{id}/mistakes/{question_id}/retry` | grade a new try (`{"answer"}`), same grader as quizzes; 404 not a mistake of this student, 502 model failure |
| `GET /courses/jobs/{id}` | indexing progress: `queued`/`running`/`done`/`failed`, message, pages, passages added |
| `GET /openapi.json` | reachability check in the Developer panel (the backend has no health endpoint) |

## Quiz hints, course selector, mistake notebook, book pages

- **Quiz hints** (Quiz Center, "Give me a hint"). Two per question, before the quiz is submitted. The backend knows the right
  answer and checks every hint against it; a hint that reveals it is rewritten once, then replaced by the page to read
  (`learning/hints.py`). Hints are saved (`quiz_hints`, created automatically) and do not change the score or mastery.
- **Course selector and suggested questions** (Tutor). Choosing another course starts a new conversation. Suggestions are written
  by the model from passages of that course, once, then read from `suggestions.json` next to the index until the course changes;
  without the model, chapter titles are used (`api/suggestions.py`).
- **Mistake notebook** (Mistakes tab). Retries are stored in their own table (`mistake_reviews`, created automatically) and never
  change quiz results, progress or mastery. A mistake is "fixed" when the latest try is correct.
- **Book pages.** "Open page N in the book" renders the real PDF page, so formulas that were extracted badly can be read.

## What the API does not provide (so the UI does not pretend to)

- **No list of conversations.** The History tab lists conversations created from this browser (their ids are
  kept in localStorage); messages themselves always come from the backend. Course ids are free text with a recent list.
- **History has no sources.** `/history` returns only `role` and `content`, so reopened conversations show text without
  retrieved passages. Sources are shown for answers received in the current session.
- **No structured reliability or retrieval metadata.** Formula-reliability warnings exist only as `Note:` lines appended
  to math answers; the UI splits them off and shows them as "Answer check · added by the backend". Retrieval scores, ranks
  and chunk types are not in the response, so none are displayed.
- **Quiz correct answers are never sent before grading.** The grader's feedback after submission contains the explanation.
- **No rename for conversations; no per-topic trend beyond the quiz percentages the profile returns.**

## Testing

| Command | What it covers |
|---|---|
| `cd frontend && npm test` | 32 tests: API client (UTF-8, errors, timeouts), KaTeX rendering (fractions, radicals, indices, matrices, invalid LaTeX), tutor/quiz/dashboard/history/developer flows with mocked responses, retry without duplicates |
| `EDUMIND_E2E_URL=http://127.0.0.1:4173/api npm test` | adds 7 live tests that call a running backend through the proxy |
| `python -m pytest -q` | backend suite including `tests/test_api_cors.py` |

Live run against the stub backend (no LLM key needed), from the repository folder, in three windows:

```powershell
python -m tests.e2e_stub_backend --port 8765
cd frontend; $env:EDUMIND_BACKEND_URL="http://127.0.0.1:8765"; npm run build; npm run preview
$env:EDUMIND_E2E_URL="http://127.0.0.1:4173/api"; npm test
```

The stub proves the plumbing only (contracts, UTF-8, grading, proxy). It says nothing about answer quality, retrieval or
real LLM behaviour. For a real Groq run use `scripts/smoke_llm.py` (see docs/llm-providers.md); the Developer screen shows the active provider/model.
