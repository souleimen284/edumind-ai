# LLM providers

EduMind talks to its language model through one factory, `edumind.rag.providers.create_llm_provider(provider, model)`.
Every call site (tutor, intent classification, query rewriting, quiz generation, solver check, short-answer grading)
receives an `LLMProvider` with `generate(prompt) -> str`, so the RAG, LangGraph, math and quiz code do not know which
provider is active.

| Provider | Default model | Key | Notes |
|---|---|---|---|
| `groq` (default) | `openai/gpt-oss-120b` | `GROQ_API_KEY` | via `langchain-groq` (`ChatGroq`) |
| `gemini` (optional) | `gemini-3.5-flash` | `GEMINI_API_KEY` | REST; also used by Milestone 6 math **vision** extraction, which stays Gemini-only |

## Configure Groq

1. Create a key at https://console.groq.com/keys (free tier, no card).
2. Put it in your environment or in a local `.env` in the repository folder (gitignored; never commit it, never paste it into chat):

```powershell
# one PowerShell session
$env:GROQ_API_KEY = "<your key>"
# or persist for your user
setx GROQ_API_KEY "<your key>"        # then open a NEW terminal
```

`.env` alternative (same folder as `pyproject.toml`): `GROQ_API_KEY=...`. Values already in the real environment win over `.env`.

3. Install and start:

```powershell
pip install -r requirements.txt        # adds langchain-groq
python -m edumind.api
```

Settings (plain `LLM_PROVIDER` / `LLM_MODEL` or the `EDUMIND_`-prefixed names; the prefixed ones win):

| Variable | Default |
|---|---|
| `LLM_PROVIDER` | `groq` |
| `LLM_MODEL` | `openai/gpt-oss-120b` (or `gemini-3.5-flash` when the provider is `gemini`) |
| `GROQ_API_KEY` | none (required for `groq`) |

The active provider and model (never the key) are shown on the **Developer** screen and at `GET /system/llm`.

## Switch back to Gemini

```powershell
$env:LLM_PROVIDER = "gemini"
$env:GEMINI_API_KEY = "<your key>"
python -m edumind.api
```

## Model availability and limits

Groq free-tier limits are per model and per organization and change over time; at the time of writing the published
`openai/gpt-oss-120b` free limits are about 30 requests/min, 1,000 requests/day, 8,000 tokens/min and 200,000 tokens/day
(see https://console.groq.com/docs/rate-limits). Check the console for your current numbers. Model ids can be withdrawn:
if `openai/gpt-oss-120b` becomes unavailable, set `LLM_MODEL` to another model from the Groq model list.

## Failure handling

Failures are typed (`LLMError.kind`) and reach the user as an error with a hint, never as "insufficient context" and
never as an invented answer. The API answers HTTP 502 on the tutor endpoint and 422 on quiz generation; the frontend keeps its Retry button.

| Situation | Behaviour |
|---|---|
| 429, daily quota (per-day / TPD / RPD in the message) | no retry; "daily quota exhausted" |
| 429, per-minute limit | at most 2 retries, waiting `retry-after` (capped at 20 s) |
| 5xx, timeout, network | at most 2 retries with 1 s / 2 s backoff, 60 s total budget |
| 401 / 403 | no retry; "check GROQ_API_KEY" |
| 404 / unknown model | no retry; "check LLM_MODEL" |
| 400 / 413 | no retry |
| empty or truncated output (`finish_reason=length`) | error, no retry |

## Fewer model calls

* Greetings and clearly self-contained course questions ("Qu'est-ce que…", "Comment calculer…", "What is…") skip the
  intent-classification call; anything ambiguous, short or referring to earlier turns still uses the model.
* The question-rewriting call is skipped when the message already stands alone (4+ words, no pronoun/reference words).
* Equivalent math answers are graded without any model call; math quizzes keep their independent solver check.

A typical tutor message is now one Groq call (two for follow-ups that need rewriting).

## Real smoke test

Start the backend with your key available, then in a second window:

```powershell
python scripts/smoke_llm.py --course math
```

It makes about four calls (French question, math explanation, one-question quiz), prints the active provider/model and
OK/FAIL per step, and never reads or prints a key.

## Adding another provider

Implement `LLMProvider.generate`, raise `LLMError` with a `kind`, and register a factory in `_FACTORIES` in
`rag/providers.py`.
