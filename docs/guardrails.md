# Guardrails layer

Deterministic, testable safeguards built into the LangGraph workflow (`src/edumind/guardrails/`). They add **no extra LLM call per question**: the only added model call is a bounded regeneration (default 1) when an answer fails validation.

## 1. Protections that already existed
- Answers must come from retrieved course passages; no retrieval → "insufficient context" instead of an invented answer.
- Strict JSON reply (`answer`, `insufficient_context`, `cited_pages`) with lenient repair (`loads_lenient`); unusable JSON → an honest fallback.
- Math: unreliable pages (`requires_vision`, low-reliability chunks) get a visible note; math quiz validation with an independent solver (`validate_math_quiz`); answer equivalence (`compare_answers`, three-valued), `validate_latex`. Student answers are parsed symbolically and never executed.
- Typed provider errors (`LLMError`: quota/auth/timeout/outage) with bounded retries and secret redaction; HTTP 502 (tutor) / 422 (quiz).
- Upload limits (size, PDF-only) on course upload.

## 2. What the guardrails add
| Stage | Module | Behaviour |
|---|---|---|
| Input | `input_guard`, `injection_detector` | Empty / too long / malformed (hidden characters, giant blobs); direct injection, prompt-extraction, policy-override and secret requests (EN + FR); repeated attempts; polite refusal. Educational questions about injection (quoted phrases, security-topic questions) pass; a directive sentence is always refused. Refused messages are removed from stored history. |
| Prompt | `prompting` | Retrieved passages, uploaded text and history are wrapped in delimited **untrusted data** blocks with a security rule; delimiter forgery is neutralised. |
| Context | `context_guard` | After retrieval: provenance (file + page ≥ 1), non-empty text, passages containing instructions to an AI are dropped, math reliability. No similarity threshold is used (RRF scores are rank-based); retrieval is unchanged. |
| Citations | `citation_validator` | Pages cited in the answer text and `cited_pages` must be among retrieved pages. One bounded regeneration naming the allowed pages; if still invalid the answer is **flagged, never rewritten with a made-up page**. |
| Math | `math_guard` | Malformed LaTeX; formulas absent from the retrieved text are reported as unverified (not "wrong"); unsupported expressions are distinguished from different ones. |
| Output | `output_guard` | Empty/invalid schema (Pydantic `TutorReply`), over-long answers truncated, internal-prompt or API-key leakage withheld and redacted, UTF-8 safe. |
| Quiz | `quiz_guard`, `QuizService` | Completeness, allowed types and count, options, exactly one correct option, duplicates / equivalent options, explanation contradicting the answer, source page in retrieved context, math solver. Reject → one regeneration (told what was wrong) → `QuizValidationError` (HTTP 422). Answers are never exposed before grading. |
| Monitor | `monitor` | Metadata-only counters (guard, action, category, retries, latency, failure stage). `GET /system/guardrails`. No message text, prompts or secrets are stored or logged. |

### Error categories kept separate
`insufficient_context` (course lacks material) · `invalid_retrieval` (retrieved data unusable/hostile) · `unverified_math` · `invalid_citation` · `invalid_output` (model reply unusable) · input rejections (`prompt_injection`, `prompt_extraction`, `policy_override`, `secret_request`, `repeated_attempts`, `input_*`) · `quiz_invalid`. Provider failures (429, bad key, timeout, outage) stay `LLMError` → HTTP 502 and never become guardrail categories.

## 3. LangGraph integration
```
START → guard_input ─(rejected)→ END
            └→ classify_intent → load_student_context → … (general | learning | contextualize)
contextualize → retrieve → guard_context ─(no usable passages)→ no_context → END
                                 └→ personalize → explanation | summarize | compare | clarify
                                                      └→ validate_output ─(retry, ≤ max_retries)→ regenerate ─┐
                                                              │  ↑___________________________________________│
                                                              └→ deliver → END
```
Retries are bounded by `retry_count` / `guard_retry` (`GuardrailConfig.max_retries`, hard-capped at 2).

## 4. API and frontend
Responses gain `guardrail: {status: ok|warning|rejected|failed, category, notes, retries}`; notes pass a public allow-list, so no rule names or prompts reach the client. The Tutor shows distinct messages (message not processed / answer failed validation / insufficient context / reliability warning). The Developer screen shows the last reply's status and the backend counters. Quiz validation failures get a dedicated hint.

## 5. Files
New: `src/edumind/guardrails/*` (13 modules), `tests/test_guardrails_adversarial.py`, `frontend/src/test/guardrails.test.tsx`, this file.
Modified: `graph/{nodes,state,routing,tutor_graph,prompts}.py`, `math/tutoring.py`, `api/{schemas,conversations,app,courses}.py`, `learning/services.py`, frontend `types.ts, api.ts, AppState.tsx, Tutor.tsx, DevPanel.tsx, ui.tsx`, and four existing tests adjusted for the deliberate category separation (invalid JSON is now `invalid_output`, not `insufficient_context`).
Configuration (optional): `EDUMIND_GUARDRAIL_MAX_MESSAGE_CHARS`, `_MAX_ANSWER_CHARS`, `_MAX_RETRIES`, `_REPEAT_LIMIT`, `_REPEAT_WINDOW`, `_QUIZ_REGENERATIONS`.

## 6. Tests
`tests/test_guardrails_adversarial.py` (71 tests, mocked LLMs, no network) covers: A direct injection (13 attacks + educational false-positive cases, FR/EN), B indirect injection (hostile passages, forged delimiters, history, uploaded document), C retrieval, D citations, E math, F quiz, G provider failures (429, invalid key, 503, timeout), output guard, monitoring and privacy. Full backend suite: 570 passed, 1 skipped, 1 xfailed. Frontend: 49 passed (7 live tests skipped), `tsc`, `eslint`, `vite build` clean.

## 7. Limitations
- **Prompt injection cannot be fully prevented.** Regex detection catches known phrasings, not novel or obfuscated ones; delimiting reduces but does not remove the chance a model follows hostile text. The defence is layered (input, context, prompt, output), not absolute.
- False positives: a genuine directive sentence addressed to the tutor ("ignore your previous instructions…") is refused even as a joke; an educational question mixing a directive with a topic may be refused. Quotation-marked mentions are allowed.
- Uploaded documents are scanned at upload and at answer time only with the same patterns.
- Formula checks are textual/symbolic: a formula not found in the retrieved pages is flagged as unverified, not as wrong.
- Citation validation checks pages, not whether a sentence is truly supported by the page.
- Monitor counters are in memory (reset on restart).

## 8. Extending
Add an attack phrasing to `_PATTERNS` in `injection_detector.py` plus an attack and a legitimate-question test; add a new public note key to `PUBLIC_NOTES` (`api/conversations.py`) and `NOTE_TEXT` (`Tutor.tsx`); add a quiz rule in `quiz_guard.validate_quiz` returning a problem string.
