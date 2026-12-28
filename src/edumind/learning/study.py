"""Study a weak topic: a short lesson built from the student's own mistakes and the pages of the book.

Recommendations used to end with "take another quiz". A student who does not understand a topic needs to learn it
first: the key ideas, their own mistakes corrected, one example step by step, and cards to check what they remember.
The lesson is saved and only rewritten when the student has answered new questions on the topic.
"""

import json
import logging
from datetime import datetime

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator
from sqlalchemy import func, select

from edumind.guardrails.injection_detector import assess
from edumind.guardrails.output_guard import _INTERNAL, redact_secrets
from edumind.guardrails.prompting import wrap_untrusted_context
from edumind.math.tutoring import build_math_context
from edumind.rag.jsonutil import loads_lenient, repair_latex

from .models import Quiz, QuizQuestion, Student, StudentAnswer, StudyLesson
from .topics import normalize_topic

logger = logging.getLogger("edumind.study")
MAX_MISTAKES = 4


class _Text(BaseModel):
    @model_validator(mode="before")
    @classmethod
    def _clean(cls, data):
        if not isinstance(data, dict):
            return data
        return {key: redact_secrets(repair_latex(value)).strip() if isinstance(value, str) else value for key, value in data.items()}


class KeyIdea(_Text):
    title: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1, max_length=1500)
    page: int | None = None

    @field_validator("page", mode="before")
    @classmethod
    def _page(cls, value):
        return int(value) if str(value).strip().isdigit() else None


class Correction(_Text):
    mistake: str = Field(min_length=1, max_length=600)
    correction: str = Field(min_length=1, max_length=1000)


class WorkedExample(_Text):
    problem: str = Field(min_length=1, max_length=1000)
    steps: list[str] = Field(min_length=2, max_length=8)
    result: str = Field(min_length=1, max_length=600)

    @field_validator("steps")
    @classmethod
    def _steps(cls, value):
        return [redact_secrets(repair_latex(step)).strip() for step in value if step.strip()]


class MemoryCard(_Text):
    front: str = Field(min_length=1, max_length=400)
    back: str = Field(min_length=1, max_length=600)


class Lesson(_Text):
    goal: str = Field(min_length=1, max_length=400)
    key_ideas: list[KeyIdea] = Field(min_length=2, max_length=5)
    corrections: list[Correction] = Field(default_factory=list, max_length=MAX_MISTAKES)
    example: WorkedExample
    cards: list[MemoryCard] = Field(min_length=3, max_length=6)


def lesson_prompt(topic: str, context: str, mistakes: list[dict]) -> str:
    wrong = "\n".join(
        f"- Question: {m['question']}\n  Student answered: {m['answer'] or '(nothing)'}\n  Right answer: {m['correct']}" for m in mistakes
    ) or "(none recorded)"
    return f"""You are an excellent, patient high-school (Bac) tutor. A student is weak in this topic: {topic}
Write a short lesson that makes them understand it. Write in the language of the course.
Mistakes this student made:
{wrap_untrusted_context(wrong)}
Course passages, each labelled with its page:
{wrap_untrusted_context(context)}
Rules:
- goal: one sentence, spoken to the student, saying what they will be able to do.
- key_ideas: 2 to 4 ideas, the simplest first. Explain in plain words, then give the formula or rule with its symbols and units. "page" is the page of the passage used, or null.
- corrections: one for each mistake above that belongs to the topic. Speak to the student directly ("tu" in French), in the language of the course: "mistake" says kindly what they answered and why it is wrong, "correction" how to think about it instead. Use an empty list when there is none.
- example: one typical exercise with simple numbers, solved in 2 to 6 short steps, each with its reason. Check the calculation. Do not reuse a quiz question above.
- cards: 3 to 5 short questions to check memory, each with a one or two sentence answer.
- Base everything on the course passages; a passage with a WARNING has unreliable formulas. Never invent a page number.
- Write formulas in LaTeX between $...$. Inside JSON every backslash is doubled, e.g. "$\\\\frac{{a}}{{b}}$".
Return only JSON:
{{"goal": "string", "key_ideas": [{{"title": "string", "text": "string", "page": number or null}}], "corrections": [{{"mistake": "string", "correction": "string"}}], "example": {{"problem": "string", "steps": ["string"], "result": "string"}}, "cards": [{{"front": "string", "back": "string"}}]}}
"""


class StudyService:
    def __init__(self, session_factory, retriever, llm) -> None:
        self.session_factory = session_factory
        self.retriever = retriever
        self.llm = llm

    def _evidence(self, session, student_id: str, course_id: str, topic: str) -> tuple[int, list[dict]]:
        """How many questions were answered on the topic, and the latest wrong ones."""
        about = (StudentAnswer.student_id == student_id, Quiz.student_id == student_id, Quiz.course_id == course_id, QuizQuestion.topic == topic)
        answered = session.scalar(select(func.count(StudentAnswer.id)).join(QuizQuestion).join(Quiz).where(*about)) or 0
        rows = session.execute(
            select(StudentAnswer, QuizQuestion).join(QuizQuestion, StudentAnswer.quiz_question_id == QuizQuestion.id)
            .join(Quiz, QuizQuestion.quiz_id == Quiz.id).where(*about, StudentAnswer.is_correct.is_(False))
            .order_by(StudentAnswer.submitted_at.desc(), StudentAnswer.id).limit(MAX_MISTAKES)
        ).all()
        return answered, [{"question": q.question_text, "answer": a.submitted_answer, "correct": q.correct_option or q.expected_answer,
                           "page": q.source_page, "filename": q.source_filename} for a, q in rows]

    def lesson(self, student_id: str, course_id: str, topic: str) -> dict:
        topic = normalize_topic(topic)
        with self.session_factory() as session:
            answered, mistakes = self._evidence(session, student_id, course_id, topic)
            saved = session.get(StudyLesson, (student_id, course_id, topic))
            if saved is not None and saved.answers_seen == answered:
                return {"topic": topic, "course_id": course_id, **json.loads(saved.content)}
        results = [r for r in self.retriever.retrieve(topic, course_id, 8) if not assess(r.text, context_mode=True).suspicious]
        if not results:
            raise ValueError("The course does not contain enough material on this topic.")
        lesson = self._write(topic, build_math_context(results), mistakes)
        files = {r.page_number: r.source_filename for r in results}
        content = lesson.model_dump()
        for idea in content["key_ideas"]:  # a page is shown only when it was really read
            idea["filename"] = files.get(idea["page"])
            idea["page"] = idea["page"] if idea["filename"] else None
        with self.session_factory.begin() as session:
            if session.get(Student, student_id) is None:
                session.add(Student(id=student_id))
                session.flush()
            session.merge(StudyLesson(student_id=student_id, course_id=course_id, topic=topic, answers_seen=answered,
                                      content=json.dumps(content, ensure_ascii=False), created_at=datetime.utcnow()))
        return {"topic": topic, "course_id": course_id, **content}

    def _write(self, topic: str, context: str, mistakes: list[dict]) -> Lesson:
        prompt, feedback = lesson_prompt(topic, context, mistakes), ""
        for _ in range(2):
            raw = self.llm.generate(prompt + feedback)  # a provider failure is reported to the student, not hidden
            try:
                lesson = Lesson.model_validate(loads_lenient(raw))
                if not _INTERNAL.search(lesson.model_dump_json()):
                    return lesson
                reason = "it contained internal text"
            except ValidationError as error:
                reason = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors(include_input=False, include_url=False)[:4])
            except Exception:  # noqa: BLE001 - not JSON
                reason = "the reply was not readable JSON"
            logger.warning("Study lesson rejected: %s", reason)
            feedback = f"\nYour previous reply was unusable ({reason}). Follow the format exactly."
        raise ValueError("The lesson could not be prepared this time. Please try again.")
