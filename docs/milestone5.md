# Milestone 5: Adaptive Learning Engine

EduMind now tracks each student's learning journey and adapts its behavior to it: exercise difficulty, explanation style, and study recommendations all come from evidence in the student's own quiz results.

This document describes what was built, the rules behind it, and how to run and test it. Milestones 1-4 (ingestion, hybrid RAG, LangGraph tutor, quizzes) were reused as they are; only the grading data integrity was fixed first (Phase 0).

## 1. Updated architecture

```
                           ┌──────────────── FastAPI ────────────────┐
 student message ─────────►│ POST /conversations/{id}/messages        │  (student_id is optional)
 (+ optional student_id)   │ GET  /students/{id}/profile              │
                           │ GET  /students/{id}/recommendations      │
                           │ POST /quizzes/generate   (difficulty optional = adaptive)
                           └───────────────┬─────────────────────────┘
                                           │
   LangGraph tutor                         ▼
   ┌────────────────────────────────────────────────────────────────────────────┐
   │ classify_intent ─► load_student_context ─┬─ GENERAL ─────────► general      │
   │  (resets adaptation)   (profile, no LLM) │                                  │
   │                                          ├─ GET_PROGRESS ────► show_progress│
   │                                          ├─ GET_RECOMMENDATIONS ► recommend │
   │                                          ├─ GENERATE_QUIZ ───► generate_quiz│
   │                                          ├─ EXPLAIN_WRONG_ANSWER ► explain_wrong_answer
   │                                          │   (no student / no service: original stub reply)
   │                                          └─ other ► contextualize ► retrieve (Hybrid RAG)
   │                                                        ► personalize ► explanation | summarize | compare | clarify
   └────────────────────────────────────────────────────────────────────────────┘
                                           │ services
                                           ▼
   learning/                                                       storage (SQLite, unchanged)
   ┌─────────────────────────────────────────────────────────┐    ┌──────────────────────────┐
   │ QuizService   generate (adaptive difficulty) · grade     │───►│ students, quizzes,       │
   │ ProfileService   history → mastery, flags, profile       │    │ quiz_questions,          │
   │ RecommendationService   profile → advice + course pages  │    │ student_answers,         │
   │ analytics.py  pure rules (no I/O)                        │    │ topic_progress           │
   │ topics.py     normalization                              │    └──────────────────────────┘
   └─────────────────────────────────────────────────────────┘
```

Personalization is split across small nodes. `load_student_context` only reads data, `personalize` only chooses a teaching style, and each learning request has its own thin node that calls a service. No node contains the business rules; those live in `learning/analytics.py` and `graph/adaptation.py` as pure functions.

## 2. Database changes

**None.** The history needed for the profile is already stored: `student_answers` joined to `quiz_questions` and `quizzes` holds every answer with its topic, score, correctness, missing concepts, and the quiz completion time. The profile is computed from that on read, so there is one source of truth and nothing to keep in sync.

`topic_progress` keeps its columns. `average_score` is still the plain cumulative percentage; `mastery_level` is now a cache of the new estimate (and `progress()` recomputes it on read, so changing the rules never leaves stale labels).

Existing databases need no migration. Topics stored before Milestone 5 may use un-normalized labels; new data is normalized (see Phase 0 below).

## 3. Modules

| Module | Role |
|---|---|
| `learning/topics.py` | Topic and answer normalization (trim, case, spaces; vrai/faux) |
| `learning/analytics.py` | `estimate_mastery`, `assess_topic`, difficulty mapping. Pure functions, all constants in `MasteryPolicy` |
| `learning/profile.py` | `ProfileService`: per-topic history, profile, recent mistakes |
| `learning/recommendations.py` | `RecommendationService`: evidence-based advice with hybrid-RAG course pages |
| `learning/services.py` | `QuizService`: grading fixes, adaptive difficulty, delegates to the above |
| `graph/adaptation.py` | Pure rules: which topic is in focus, which teaching style to use |
| `graph/learning_nodes.py` | The graph nodes listed above |
| `scripts/demo_adaptive.py` | Offline demo with example students |

## 4. The rules

### Phase 0: trustworthy data
- Short answers: the LLM returns only `score`, `feedback`, `missing_concepts`. The topic and the maximum score (10) come from the stored question, and `is_correct` means `score / 10 >= passing_threshold`. Out-of-range scores are rejected (a score on another scale, such as 85/100, must never turn into full marks).
- MCQ and True/False comparison ignores case and extra spaces (vrai/faux accepted).
- A quiz requested for a topic gives every question that topic; otherwise topic labels are normalized so "Derivatives " and "derivatives" are one topic. Synonyms and translations are deliberately not merged.

### Mastery (per student, course, topic)
For each completed quiz that contains the topic, in time order, with `k = 0` for the newest:

```
weight_k = decay ** k                                   (decay = 0.7)
score    = (Σ weight_k · earned_k + prior_earned) / (Σ weight_k · possible_k + prior_possible) × 100
```

The prior is `prior_questions = 2` virtual questions answered at 50%. Effects:
- The latest quiz counts fully, the one before 70%, then 49%, and so on: recent performance matters most, and older results fade without vanishing.
- One right answer gives 67%, not 100%; one wrong answer gives 33%, not 0%. With 10 or more answers the prior barely matters.
- Questions, not quizzes, carry the weight: a 10-question quiz outweighs a 1-question quiz of the same age.

| Level | Condition |
|---|---|
| `insufficient_data` | fewer than 3 answers on the topic (the score is still reported) |
| `weak` | score < 40 |
| `needs_practice` | 40 ≤ score < 60 |
| `developing` | 60 ≤ score < 80 |
| `strong` | score ≥ 80 |

Confidence is `low` below 3 answers, `medium` below 10, `high` from 10. Every estimate carries a plain-language explanation.

### Weakness detection
A topic can carry several flags; its primary `status` is the most urgent one.

| Flag | Rule |
|---|---|
| `consistently_low` | ≥ 2 quizzes and ≥ 5 answers, and every quiz scored under 50% |
| `regressing` | same evidence rule; latest quiz is ≥ 15 points below the average of the earlier ones |
| `improving` | same evidence rule; latest quiz is ≥ 15 points above the average of the earlier ones |
| `repeated_mistakes` | ≥ 2 wrong answers, in 2 or more quizzes or sharing a missing concept |
| `isolated_mistakes` | several wrong answers, but all in one quiz and no shared concept (not yet a pattern) |
| `single_mistake` | exactly one wrong answer so far |

Status priority: `consistently_low` > `regressing` > `improving` > `repeated_mistakes` > `isolated_mistakes` > `single_mistake` > `on_track`. A topic with fewer than 3 answers is always `insufficient_data`, so one or two answers can never make a student "consistently weak". The topic's own name is not counted as a "missed concept" (multiple-choice grading records the topic that way).

### Adaptive difficulty
| Mastery of the topic | Next exercises |
|---|---|
| `weak`, `needs_practice`, `insufficient_data` / no history | `easy`: definitions, one-step application |
| `developing` | `medium`: multi-step problems |
| `strong` | `hard`: application and problem solving |

`difficulty` in `POST /quizzes/generate` is now optional. Omitted means adaptive; an explicit value always wins. A course-wide quiz (no topic) uses the average mastery of the course's assessed topics. The response includes `adaptive_difficulty` and `difficulty_reason`, and the generation prompt describes what each level means.

### Recommendations
Only topics with quiz history produce recommendations, and each one carries its evidence.

| Status | Type | Priority |
|---|---|---|
| `consistently_low`, `regressing` | `review_and_practice` | high |
| `repeated_mistakes` | `review_concepts` (names the missed concepts) | high if weak / needs_practice, else medium |
| `isolated_mistakes` | `review_concepts` | medium |
| `single_mistake` | `quick_review` | low |
| `improving` | `keep_practising` | medium if still weak / needs_practice, else low |
| `insufficient_data` | `collect_more_evidence` | low |
| `on_track` and strong | `advance` | low |

The mastery level can raise (never lower) the priority, so a very bad first quiz is still `high`. Review recommendations attach course pages from the existing hybrid retriever (query: topic plus the most-missed concepts), and every recommendation includes a ready-made `generate_quiz` request. Its difficulty is left out on purpose: the adaptive engine chooses it.

### Tutor adaptation
`personalize` finds the student's topic that the question is about (full topic name, or a shared word of 4+ letters) and picks a style from its mastery level.

| Level | Style | Instruction added to the tutor prompt |
|---|---|---|
| weak, needs_practice | `foundational` | step by step from first principles, prerequisites first, one simple worked example, a closing check question |
| developing | `standard` | clear explanation, one worked example, a short practice question |
| strong | `advanced` | concise, skip basics, why the method works, an application problem |

The instruction also mentions a regressing / consistently-low / improving trend and the concepts the student keeps missing. Without a `student_id`, without history, or when the question matches no known topic, the prompt is unchanged. The adaptation never changes the facts: answers still come only from retrieved course context.

## 5. API

| Endpoint | Change |
|---|---|
| `POST /conversations/{id}/messages` | Optional `student_id`; the response adds `personalization` (style, focus topic, level), `null` when not adapted |
| `GET /students/{id}/profile?course_id=` | New: totals, per-topic mastery / status / flags / history / missed concepts, attention topics, quiz history |
| `GET /students/{id}/recommendations?course_id=&limit=` | Same fields as before, plus `type`, `reason`, `evidence`, `actions`, `suggested_difficulty`, `sources` |
| `GET /students/{id}/progress` | Same fields, plus `mastery_score`, `confidence`, `status`; `mastery_level` can now be `insufficient_data` |
| `POST /quizzes/generate` | `difficulty` optional; response adds `adaptive_difficulty`, `difficulty_reason` |

In chat, with a `student_id`: "How am I doing?", "What should I review?", "Give me a quiz on limits" and "Explain my wrong answer" are answered from stored data (progress summary, recommendations, a new adaptive quiz, the student's recent mistakes with the stored explanation and page). Without a `student_id` they keep the Milestone 4 behavior (a pointer to the matching endpoint).

## 6. Configuration

All optional environment variables (defaults shown):

| Variable | Default | Meaning |
|---|---|---|
| `EDUMIND_PASSING_THRESHOLD` | 0.6 | fraction of the maximum score that counts as correct for short answers |
| `EDUMIND_MASTERY_DECAY` | 0.7 | weight of each older quiz relative to the next newer one |
| `EDUMIND_MASTERY_PRIOR_QUESTIONS` | 2 | virtual questions at 50% that shrink tiny samples |
| `EDUMIND_MASTERY_MIN_QUESTIONS` | 3 | answers needed before a topic is classified |
| `EDUMIND_FLAG_MIN_QUESTIONS` | 5 | answers needed for trend and consistently-low flags |
| `EDUMIND_TREND_THRESHOLD` | 15 | points of change that count as improving / regressing |
| `EDUMIND_LOW_QUIZ_PERCENTAGE` | 50 | a quiz under this percentage counts as low |

## 7. Examples

Real output of the demo (`python scripts/demo_adaptive.py`), which seeds four students. It uses a scripted LLM and a stub retriever, so course page numbers are illustrative; everything else is the real code. Full output is in `docs/examples/demo_output.txt`; raw JSON for one student is in `docs/examples/amina_profile.json` and `docs/examples/amina_recommendations.json`.

**Learning profiles** (topic: level, status, quiz history):

| Student | Topic | Level | Status | Quiz history |
|---|---|---|---|---|
| Amina | derivatives | weak (20%) | `consistently_low` | 25% → 25% → 0% |
| Amina | integrals | developing (71%) | `single_mistake` | 80% |
| Youssef | derivatives | needs_practice (54%) | `improving` | 20% → 80% |
| Youssef | limits | strong (90%) | `on_track` | 100% → 100% |
| Lina | derivatives | strong (90%) | `on_track` | 100% → 100% |
| Lina | vectors | insufficient_data (33%) | `insufficient_data` | 0% (one answer) |
| Karim | (none) | | | no history, so no profile, no recommendations |

**Personalized recommendations** (Amina):

- *[high] derivatives*: "Revisit the fundamentals of derivatives: every quiz so far was below 50%. Read the course pages below, then take an easy targeted quiz." Evidence: "Mastery 20% (weak, high confidence) from 3 quiz(zes) and 12 answer(s); latest 0% vs 25% earlier; flags: consistently_low, regressing, repeated_mistakes."
- *[low] integrals*: "You made one mistake in integrals so far. A quick review of that point is enough."
- Lina's single wrong answer on vectors is *not* labelled weak: she is asked to "answer a few more questions so your level can be measured".

**The tutor adapts** when asked "Explain derivatives":

| Student | Style | Added to the LLM prompt |
|---|---|---|
| Amina (weak, consistently low) | `foundational` | "Explain step by step from first principles. Recall the prerequisite ideas first, use simple wording and one fully worked, simple example, and end with a one-line check question the student can answer. Their results on this topic have been low every time, so be patient and encouraging." |
| Youssef (needs practice, improving) | `foundational` | the same basis, plus "Their results on this topic are improving; acknowledge the progress briefly." |
| Lina (strong) | `advanced` | "Be concise and skip the basics. Focus on why the method works, edge cases, and an application or extension problem that combines several ideas." |
| Karim (no history) | none | prompt unchanged |

**Adaptive difficulty** for the next quiz: Amina derivatives `easy`, integrals `medium`; Youssef derivatives `easy`, limits `hard`; Lina derivatives `hard`, vectors `easy`; Karim `easy`.

## 8. Tests

124 tests pass (18 from Milestones 1-4, unchanged apart from one assertion described below, and 106 new).

| File | Tests | Covers |
|---|---|---|
| `tests/test_grading.py` | 12 | MCQ / True-False normalization, short-answer integrity (topic, max score, threshold, rejected scores), topic normalization |
| `tests/test_analytics.py` | 21 | mastery formula, levels, recency, small samples, every weakness flag, policy validation |
| `tests/test_profile.py` | 13 | profile persistence across restarts, history order, student and course isolation, `/profile` endpoint |
| `tests/test_adaptive_difficulty.py` | 24 | level and score mapping, topic and course quizzes, explicit override, no data leaks |
| `tests/test_recommendations.py` | 15 | each status gives the expected advice, evidence, sources, no invented advice, API compatibility |
| `tests/test_adaptive_tutor.py` | 21 | adaptation rules, adapted prompts, per-turn reset, all learning intents through the graph, fallbacks, API |

```bash
python -m pytest -q
python scripts/demo_adaptive.py
```

## 9. Behavior changes and limitations

- **Changed:** one correct answer used to make a topic `strong`; it is now `insufficient_data`. The one existing assertion that expected this (`tests/test_learning.py`) was updated. `mastery_level` can now also be `insufficient_data` in `/progress`.
- **Changed:** `difficulty` in quiz requests defaults to adaptive instead of `medium`.
- Topic matching is by normalized name only; "dérivées" and "derivatives" are different topics. Synonym merging would need a curated topic list.
- Focus-topic detection for the tutor is a keyword match against the student's own topics. A question phrased without the topic name ("how do I differentiate?") is not adapted.
- Quiz question types requested are not enforced after generation, and quiz citations are not yet checked against retrieved chunks (known from the audit, not part of this milestone).
- The student id is still an explicit request field (development only, no authentication). Do not expose the API to untrusted users.
- Mastery uses points from the grader. Short-answer scores depend on the LLM's rubric grading, so they are the least objective input; multiple-choice and true/false grading is deterministic.
- Math formulas are missing from the extracted PDF text (audit finding), which limits answer and quiz quality for the math course regardless of personalization.
