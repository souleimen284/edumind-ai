"""Quiz generation, grading, progress, and recommendation services."""

import json
import logging
import re
from datetime import datetime
from uuid import uuid4

from sqlalchemy import func, select

from edumind.math.compare import compare_answers
from edumind.rag.jsonutil import loads_lenient, repair_latex
from edumind.guardrails import GuardrailConfig, QuizValidationError, validate_quiz, wrap_untrusted_context
from edumind.math.quiz import QUIZ_RULES
from edumind.math.tutoring import build_math_context, is_math_results
from edumind.rag.context_builder import build_context
from edumind.rag.providers import LLMProvider
from edumind.retrieval.hybrid_retriever import HybridRetriever
from edumind.retrieval.models import RetrievalResult

from .analytics import (
    DIFFICULTY_GUIDE, MasteryPolicy, assess_topic, difficulty_for_level,
    difficulty_for_score, estimate_mastery,
)
from .hints import HintService
from .mistakes import MistakeService
from .models import Quiz, QuizQuestion, Student, StudentAnswer, TopicProgress
from .profile import ProfileService
from .recommendations import RecommendationService
from .report import ReportService, _utc
from .schemas import GeneratedQuiz, QuizGenerateRequest, ShortAnswerGrade, describe_quiz_error
from .study import StudyService
from .topics import normalize_text, normalize_topic, normalize_true_false


logger = logging.getLogger("edumind.quiz")


def _parse_json(raw: str) -> dict:
    return loads_lenient(raw)


MAX_QUESTION_SCORE = 10.0


def short_answer_prompt(question: QuizQuestion, submitted: str, check_note: str = "") -> str:
    return f"""You are grading a high-school student's short answer.
Grade the meaning of the answer against the reference answer, not its wording.

Question: {question.question_text}
Reference answer: {question.expected_answer}
Reference explanation: {question.explanation}
Student answer: {submitted}
{check_note}
Rubric (score from 0 to 10):
- 10: every key idea of the reference answer is present and correct.
- 7-9: the key ideas are present, with a minor omission or imprecision.
- 4-6: partially correct; at least one important idea is missing or wrong.
- 1-3: mostly incorrect, but contains one relevant correct element.
- 0: incorrect, empty, or unrelated to the question.

Rules:
- Accept equivalent notation, phrasing, or language (French or English).
- Do not penalize spelling mistakes that do not change the meaning.
- For mathematics, judge the reasoning and the result, not the formatting: equivalent expressions are equally correct.
  When the answer is wrong, the feedback must name the specific error (for example a sign error, a missing term,
  a wrong formula or a wrong assumption) and the first incorrect step if the student showed their work.
- missing_concepts lists the key ideas from the reference answer that the student
  did not state correctly; it is empty when nothing is missing.

Return only JSON: {{"score": number between 0 and 10, "feedback": "one or two sentences for the student", "missing_concepts": ["string"]}}
"""


class QuizService:
    def __init__(
        self,
        session_factory,
        retriever: HybridRetriever,
        llm: LLMProvider,
        passing_threshold: float = 0.6,
        mastery_policy: MasteryPolicy | None = None,
    ):
        if not 0 < passing_threshold <= 1:
            raise ValueError("passing_threshold must be in (0, 1]")
        self.session_factory = session_factory
        self.retriever = retriever
        self.llm = llm
        self.passing_threshold = passing_threshold
        self.mastery_policy = mastery_policy or MasteryPolicy()
        self.profiles = ProfileService(session_factory, self.mastery_policy)
        self.recommender = RecommendationService(self.profiles, retriever)
        self.mistakes = MistakeService(session_factory, self._evaluate)
        self.hints = HintService(session_factory, llm)
        self.reports = ReportService(session_factory, self.profiles)
        self.study = StudyService(session_factory, retriever, llm)

    def _ensure_student(self, session, student_id: str) -> None:
        if session.get(Student, student_id) is None:
            session.add(Student(id=student_id))

    def choose_difficulty(self, request: QuizGenerateRequest) -> tuple[str, str]:
        """Return (difficulty, reason). An explicit request always wins; otherwise the
        difficulty follows the student's demonstrated mastery of the topic (or course)."""
        if request.difficulty:
            return request.difficulty, "Difficulty chosen explicitly in the request."
        if request.topic and request.topic.strip():
            mastery = self.profiles.topic_mastery(request.student_id, request.course_id, request.topic)
            difficulty = difficulty_for_level(mastery.level)
            return difficulty, f"Adaptive: mastery of '{normalize_topic(request.topic)}' is {mastery.level}. {mastery.explanation}"
        score = self.profiles.course_mastery_score(request.student_id, request.course_id)
        if score is None:
            return "easy", "Adaptive: no reliable history in this course yet, starting with foundational questions."
        return difficulty_for_score(score, self.mastery_policy), (
            f"Adaptive: average mastery across the course's assessed topics is {score:.0f}%."
        )

    def generate(self, request: QuizGenerateRequest) -> dict:
        query = request.topic or f"key concepts in {request.course_id}"
        results = self.retriever.retrieve(query, request.course_id, max(request.question_count * 2, 5))
        if not results:
            raise ValueError("The course does not contain enough material to generate a quiz")
        math_mode = is_math_results(results)
        context = build_math_context(results) if math_mode else build_context(results)
        difficulty, difficulty_reason = self.choose_difficulty(request)
        prompt = (
            f"Generate exactly {request.question_count} unique grounded questions as JSON. "
            f"Difficulty={difficulty} ({DIFFICULTY_GUIDE[difficulty]}); "
            f"types={request.question_types}; topic={request.topic or 'course concepts'}.\n"
            "Return {\"title\": string, \"questions\": [question objects]}. Each object must contain "
            "question_text, question_type, topic, difficulty, options, expected_answer, explanation, "
            "correct_option, source_filename, source_page. "
            'question_type is exactly "mcq", "true_false" or "short_answer". '
            "For mcq: options is a list of 3 or 4 strings, and correct_option and expected_answer both repeat the full text "
            "of the right option (never a letter such as B). For true_false: options is [], correct_option is null and "
            'expected_answer is "true" or "false" in English. For short_answer: options is [] and correct_option is null. '
            "source_page is a number and source_filename is copied from the context. Use only the context and cite its page.\n"
            + (QUIZ_RULES + "\n" if math_mode else "")
            + f"Context:\n{wrap_untrusted_context(context)}"
        )
        validation = None
        attempts = 1 + GuardrailConfig.from_environment().quiz_regenerations  # one controlled regeneration
        feedback = ""
        for attempt in range(attempts):
            try:
                quiz_data = GeneratedQuiz.model_validate(_parse_json(self.llm.generate(prompt + feedback)))
            except RuntimeError:
                raise  # the provider failed (quota, key, timeout): report that, not "invalid quiz"
            except Exception as error:
                reason = describe_quiz_error(error)
                logger.warning("Generated quiz rejected (attempt %d of %d): %s", attempt + 1, attempts, reason)
                if attempt + 1 < attempts:
                    feedback = f"\nThe previous reply did not follow the format ({reason}). Correct exactly that."
                    continue
                raise RuntimeError(f"LLM returned an invalid quiz ({reason})") from error
            validation = validate_quiz(
                quiz_data.questions, results, math_mode=math_mode, llm=self.llm,
                requested_types=list(request.question_types), requested_count=request.question_count,
            )
            if validation.ok:
                break
            if attempt + 1 < attempts:
                feedback = ("\nYour previous attempt had these problems; fix them and regenerate:\n- "
                            + "\n- ".join(validation.problems))
        if validation is not None and not validation.ok:
            raise QuizValidationError(validation.problems)
        normalized = [question.question_text.strip().lower() for question in quiz_data.questions]
        if len(set(normalized)) != len(normalized):
            raise ValueError("Generated quiz contains duplicate questions")
        # A quiz requested for a topic belongs to that topic: the LLM's per-question
        # labels are not trusted for grouping. Otherwise its labels are normalized.
        requested_topic = normalize_topic(request.topic) if request.topic and request.topic.strip() else None
        with self.session_factory.begin() as session:
            self._ensure_student(session, request.student_id)
            quiz = Quiz(
                id=str(uuid4()), student_id=request.student_id, course_id=request.course_id,
                title=quiz_data.title, topic=requested_topic, difficulty=difficulty,
                question_count=len(quiz_data.questions),
            )
            for question in quiz_data.questions:
                quiz.questions.append(QuizQuestion(
                    id=str(uuid4()), question_text=question.question_text,
                    question_type=question.question_type,
                    topic=requested_topic or normalize_topic(question.topic),
                    difficulty=difficulty, options_json=json.dumps(question.options),
                    expected_answer=question.expected_answer, explanation=question.explanation,
                    correct_option=question.correct_option, source_filename=question.source_filename,
                    source_page=question.source_page,
                ))
            session.add(quiz)
        response = {**self.public_quiz(quiz), "adaptive_difficulty": request.difficulty is None,
                    "difficulty_reason": difficulty_reason}
        if validation is not None and math_mode:
            response["math_validation"] = validation.summary()
        return response

    @staticmethod
    def public_quiz(quiz: Quiz) -> dict:
        return {
            "id": quiz.id, "title": quiz.title, "course_id": quiz.course_id,
            "topic": quiz.topic, "difficulty": quiz.difficulty, "status": quiz.status,
            "questions": [
                {"id": q.id, "question_text": q.question_text, "question_type": q.question_type,
                 "topic": q.topic, "difficulty": q.difficulty,
                 "options": json.loads(q.options_json or "[]"),
                 "source_filename": q.source_filename, "source_page": q.source_page}
                for q in quiz.questions
            ],
        }

    def get(self, quiz_id: str, student_id: str) -> dict:
        with self.session_factory() as session:
            quiz = session.get(Quiz, quiz_id)
            if quiz is None or quiz.student_id != student_id:
                raise LookupError("Quiz not found")
            public, hints = self.public_quiz(quiz), self.hints.given(session, quiz_id)
            for question in public["questions"]:
                question["hints"] = hints.get(question["id"], [])
            return public

    def submit(self, quiz_id: str, student_id: str, answers: dict[str, str]) -> dict:
        with self.session_factory.begin() as session:
            quiz = session.get(Quiz, quiz_id)
            if quiz is None or quiz.student_id != student_id:
                raise LookupError("Quiz not found")
            if quiz.status == "completed":
                raise ValueError("Quiz has already been submitted")
            evaluations = []
            for question in quiz.questions:
                if question.id not in answers:
                    raise ValueError(f"Missing answer for question {question.id}")
                submitted = answers[question.id].strip()
                evaluation = self._evaluate(question, submitted)
                session.add(StudentAnswer(
                    id=str(uuid4()), quiz_question_id=question.id, student_id=student_id,
                    submitted_answer=submitted, score=evaluation["score"], max_score=evaluation["max_score"],
                    feedback=evaluation["feedback"], missing_concepts=json.dumps(evaluation["missing_concepts"]),
                    is_correct=evaluation["is_correct"],
                ))
                evaluations.append({"question_id": question.id, **evaluation})
            quiz.status = "completed"
            quiz.completed_at = datetime.utcnow()
            session.flush()  # make this quiz's answers visible to the history query below
            self._update_progress(session, student_id, quiz.course_id, evaluations)
            total = sum(item["score"] for item in evaluations)
            maximum = sum(item["max_score"] for item in evaluations)
            return {"quiz_id": quiz.id, "total_score": total, "max_score": maximum,
                    "percentage": total / maximum * 100 if maximum else 0,
                    "correct_answers": sum(item["is_correct"] for item in evaluations),
                    "incorrect_answers": sum(not item["is_correct"] for item in evaluations),
                    "evaluations": evaluations}

    def _evaluate(self, question: QuizQuestion, submitted: str) -> dict:
        """Grade one answer. The topic and maximum score always come from the question."""
        if question.question_type == "mcq":
            correct = normalize_text(submitted) == normalize_text(question.correct_option or "")
            if not correct and submitted and question.correct_option:
                # "2x+1" and "1 + 2x" are the same option; equivalence only ever upgrades a grade
                correct = compare_answers(question.correct_option, submitted).equivalent
            score = MAX_QUESTION_SCORE if correct else 0.0
            feedback = question.explanation if correct else f"Correct option: {question.correct_option}"
            missing = [] if correct else [question.topic]
        elif question.question_type == "true_false":
            expected = normalize_true_false(question.expected_answer)
            correct = expected is not None and normalize_true_false(submitted) == expected
            score = MAX_QUESTION_SCORE if correct else 0.0
            feedback = question.explanation
            missing = [] if correct else [question.topic]
        elif not submitted:
            # A blank short answer is wrong by definition; no LLM call is needed.
            score, feedback, missing = 0.0, "No answer was given.", [question.topic]
        else:
            comparison = compare_answers(question.expected_answer, submitted)
            if comparison.equivalent:
                # Mathematically identical to the reference: full marks without an LLM call.
                score, missing = MAX_QUESTION_SCORE, []
                feedback = f"Correct: your answer is mathematically equivalent to the reference. {question.explanation}"
            else:
                note = ""
                if comparison.verdict == "different":
                    note = ("Automatic algebraic check: the student's expression is NOT equivalent to the "
                            "reference answer" + (" (it is numerically close, so it may only be a rounding "
                                                  "difference)." if comparison.numerically_close else "."))
                try:
                    grade = ShortAnswerGrade.model_validate(_parse_json(
                        self.llm.generate(short_answer_prompt(question, submitted, note))))
                except Exception as error:
                    raise RuntimeError("LLM returned an invalid answer evaluation") from error
                score, feedback, missing = grade.score, repair_latex(grade.feedback), grade.missing_concepts
        return {
            "score": float(score),
            "max_score": MAX_QUESTION_SCORE,
            # Correctness is a policy decision, not the LLM's: score / max >= threshold.
            "is_correct": score / MAX_QUESTION_SCORE >= self.passing_threshold,
            "feedback": feedback,
            "missing_concepts": missing,
            "topic": question.topic,
        }

    def _update_progress(self, session, student_id, course_id, evaluations):
        grouped = {}
        for item in evaluations:
            topic = normalize_topic(item["topic"])
            grouped.setdefault(topic, [0, 0, 0])
            grouped[topic][0] += item["score"]
            grouped[topic][1] += item["max_score"]
            grouped[topic][2] += 1
        for topic, (earned, possible, attempts) in grouped.items():
            progress = session.scalar(select(TopicProgress).where(
                TopicProgress.student_id == student_id, TopicProgress.course_id == course_id,
                TopicProgress.topic == topic,
            ))
            if progress is None:
                progress = TopicProgress(student_id=student_id, course_id=course_id, topic=topic)
                session.add(progress)
            progress.attempts = (progress.attempts or 0) + attempts
            progress.total_earned_points = (progress.total_earned_points or 0) + earned
            progress.total_possible_points = (progress.total_possible_points or 0) + possible
            progress.average_score = progress.total_earned_points / progress.total_possible_points * 100
            progress.updated_at = datetime.utcnow()
        # `average_score` stays the plain cumulative percentage. `mastery_level` is a cache of
        # the recency-weighted estimate (analytics.estimate_mastery); progress() recomputes it on read.
        session.flush()
        history = self.profiles.topic_results(session, student_id, course_id)
        for progress in session.scalars(select(TopicProgress).where(
            TopicProgress.student_id == student_id, TopicProgress.course_id == course_id,
        )):
            progress.mastery_level = estimate_mastery(
                history.get((course_id, progress.topic), []), self.mastery_policy
            ).level

    def progress(self, student_id: str, course_id: str | None = None) -> list[dict]:
        with self.session_factory() as session:
            statement = select(TopicProgress).where(TopicProgress.student_id == student_id)
            if course_id:
                statement = statement.where(TopicProgress.course_id == course_id)
            history = self.profiles.topic_results(session, student_id, course_id)
            summaries = []
            for item in session.scalars(statement):
                results = history.get((item.course_id, item.topic), [])
                mastery = estimate_mastery(results, self.mastery_policy)
                summaries.append({
                    "course_id": item.course_id, "topic": item.topic, "attempts": item.attempts,
                    "average_score": item.average_score, "mastery_level": mastery.level,
                    "mastery_score": mastery.score, "confidence": mastery.confidence,
                    "status": assess_topic(results, item.topic, self.mastery_policy).status,
                })
            return summaries

    def profile(self, student_id: str, course_id: str | None = None) -> dict:
        return self.profiles.get_profile(student_id, course_id)

    def recent_mistakes(self, student_id: str, course_id: str | None = None, limit: int = 3) -> list[dict]:
        return self.profiles.recent_mistakes(student_id, course_id, limit)

    def recommendations(self, student_id: str, course_id: str | None = None, limit: int = 10) -> list[dict]:
        return self.recommender.recommend(student_id, course_id, limit)

    def results(self, quiz_id: str, student_id: str) -> dict:
        with self.session_factory() as session:
            quiz = session.get(Quiz, quiz_id)
            if quiz is None or quiz.student_id != student_id:
                raise LookupError("Quiz not found")
            if quiz.status != "completed":
                raise ValueError("Quiz has not been submitted")
            answers = session.scalars(
                select(StudentAnswer).join(QuizQuestion).where(
                    QuizQuestion.quiz_id == quiz_id, StudentAnswer.student_id == student_id
                )
            )
            items = [{
                "question_id": answer.quiz_question_id, "submitted_answer": answer.submitted_answer,
                "correct_answer": answer.question.correct_option or answer.question.expected_answer,
                "explanation": answer.question.explanation, "score": answer.score,
                "max_score": answer.max_score, "is_correct": answer.is_correct,
                "feedback": answer.feedback,
                "missing_concepts": json.loads(answer.missing_concepts),
            } for answer in answers]
            maximum = sum(item["max_score"] for item in items)
            earned = sum(item["score"] for item in items)
            return {"quiz_id": quiz_id, "total_score": earned, "max_score": maximum,
                    "percentage": earned / maximum * 100 if maximum else 0,
                    "evaluations": items}

    def list_quizzes(self, student_id: str) -> list[dict]:
        with self.session_factory() as session:
            quizzes = session.scalars(
                select(Quiz).where(Quiz.student_id == student_id).order_by(Quiz.created_at.desc())
            )
            return [{
                "id": quiz.id, "course_id": quiz.course_id, "title": quiz.title,
                "status": quiz.status, "created_at": _utc(quiz.created_at), "completed_at": _utc(quiz.completed_at),
                "questions": len(quiz.questions), **self._score(quiz),
            } for quiz in quizzes]

    @staticmethod
    def _score(quiz: Quiz) -> dict:
        answers = [answer for question in quiz.questions for answer in question.answers]
        possible = sum(answer.max_score for answer in answers)
        return {"correct": sum(bool(answer.is_correct) for answer in answers) if answers else None,
                "percentage": round(sum(answer.score for answer in answers) / possible * 100, 1) if possible else None}

    def list_students(self) -> list[dict]:
        """Students who have at least one quiz, the most recently active first."""
        with self.session_factory() as session:
            last = func.max(func.coalesce(Quiz.completed_at, Quiz.created_at))
            rows = session.execute(
                select(Quiz.student_id, func.count(Quiz.id), func.count(Quiz.completed_at), last)
                .group_by(Quiz.student_id).order_by(last.desc(), Quiz.student_id)
            ).all()
        return [{"student_id": student, "quizzes": total, "completed": done, "last_active": _utc(when)} for student, total, done, when in rows]
