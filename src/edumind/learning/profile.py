"""Student learning profile, derived from the answers already stored in SQLite.

No extra tables: `student_answers` joined to `quiz_questions` and `quizzes` already
holds every answer with its topic, score and quiz completion time. The profile is
computed from that history on read, so there is a single source of truth.
"""

import json
from collections import Counter
from datetime import datetime

from sqlalchemy import select

from .analytics import (
    ATTENTION_STATUSES, INSUFFICIENT_DATA, NEEDS_PRACTICE, STATUS_PRIORITY, WEAK,
    MasteryEstimate, MasteryPolicy, QuizTopicResult, assess_topic, estimate_mastery,
)
from .models import Quiz, QuizQuestion, StudentAnswer
from .topics import normalize_text, normalize_topic

TopicKey = tuple[str, str]  # (course_id, normalized topic)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


class ProfileService:
    def __init__(self, session_factory, policy: MasteryPolicy | None = None) -> None:
        self.session_factory = session_factory
        self.policy = policy or MasteryPolicy()

    def _rows(self, session, student_id: str, course_id: str | None):
        statement = (
            select(StudentAnswer, QuizQuestion, Quiz)
            .join(QuizQuestion, StudentAnswer.quiz_question_id == QuizQuestion.id)
            .join(Quiz, QuizQuestion.quiz_id == Quiz.id)
            .where(
                Quiz.student_id == student_id,
                StudentAnswer.student_id == student_id,
                Quiz.status == "completed",
            )
            .order_by(Quiz.completed_at, Quiz.created_at, Quiz.id)
        )
        if course_id:
            statement = statement.where(Quiz.course_id == course_id)
        return session.execute(statement).all()

    def topic_results(
        self, session, student_id: str, course_id: str | None = None
    ) -> dict[TopicKey, list[QuizTopicResult]]:
        """Per-topic, per-quiz results, each list ordered oldest to newest."""
        grouped: dict[TopicKey, dict[str, dict]] = {}
        for answer, question, quiz in self._rows(session, student_id, course_id):
            topic = normalize_topic(question.topic)
            bucket = grouped.setdefault((quiz.course_id, topic), {}).setdefault(
                quiz.id,
                {"completed_at": quiz.completed_at, "earned": 0.0, "possible": 0.0,
                 "questions": 0, "wrong": 0, "concepts": []},
            )
            bucket["earned"] += answer.score
            bucket["possible"] += answer.max_score
            bucket["questions"] += 1
            if not answer.is_correct:
                bucket["wrong"] += 1
                bucket["concepts"].extend(json.loads(answer.missing_concepts or "[]"))
        return {
            key: [
                QuizTopicResult(
                    quiz_id=quiz_id, completed_at=data["completed_at"], earned=data["earned"],
                    possible=data["possible"], questions=data["questions"], wrong=data["wrong"],
                    missing_concepts=tuple(data["concepts"]),
                )
                for quiz_id, data in quizzes.items()
            ]
            for key, quizzes in grouped.items()
        }

    def topic_mastery(self, student_id: str, course_id: str, topic: str) -> MasteryEstimate:
        """Mastery estimate for one topic (never raises; no history means insufficient data)."""
        with self.session_factory() as session:
            results = self.topic_results(session, student_id, course_id)
        return estimate_mastery(results.get((course_id, normalize_topic(topic)), []), self.policy)

    def course_mastery_score(self, student_id: str, course_id: str) -> float | None:
        """Average mastery score over the course's topics that have enough evidence, or None."""
        with self.session_factory() as session:
            results = self.topic_results(session, student_id, course_id)
        estimates = [estimate_mastery(history, self.policy) for history in results.values()]
        scores = [item.score for item in estimates if item.level != INSUFFICIENT_DATA]
        return sum(scores) / len(scores) if scores else None

    def recent_mistakes(self, student_id: str, course_id: str | None = None, limit: int = 3) -> list[dict]:
        """The student's most recent wrong answers, newest first, with the stored explanation."""
        statement = (
            select(StudentAnswer, QuizQuestion, Quiz)
            .join(QuizQuestion, StudentAnswer.quiz_question_id == QuizQuestion.id)
            .join(Quiz, QuizQuestion.quiz_id == Quiz.id)
            .where(
                Quiz.student_id == student_id,
                StudentAnswer.student_id == student_id,
                StudentAnswer.is_correct.is_(False),
            )
            .order_by(StudentAnswer.submitted_at.desc(), StudentAnswer.id)
            .limit(max(limit, 0))
        )
        if course_id:
            statement = statement.where(Quiz.course_id == course_id)
        with self.session_factory() as session:
            rows = session.execute(statement).all()
        return [
            {
                "quiz_id": quiz.id, "topic": question.topic, "question_text": question.question_text,
                "submitted_answer": answer.submitted_answer,
                "correct_answer": question.correct_option or question.expected_answer,
                "explanation": question.explanation, "feedback": answer.feedback,
                "source_filename": question.source_filename, "source_page": question.source_page,
            }
            for answer, question, quiz in rows
        ]

    def topic_summary(self, course_id: str, topic: str, results: list[QuizTopicResult]) -> dict:
        mastery = estimate_mastery(results, self.policy)
        assessment = assess_topic(results, topic, self.policy)
        topic_key = normalize_text(topic)
        missed = Counter(
            concept
            for item in results
            for concept in (normalize_text(value) for value in item.missing_concepts)
            if concept and concept != topic_key
        )
        return {
            "course_id": course_id,
            "topic": topic,
            "mastery_score": mastery.score,
            "mastery_level": mastery.level,
            "confidence": mastery.confidence,
            "status": assessment.status,
            "flags": list(assessment.flags),
            "needs_attention": assessment.status in ATTENTION_STATUSES
            or mastery.level in {WEAK, NEEDS_PRACTICE},
            "questions_answered": mastery.questions,
            "quizzes_taken": mastery.quizzes,
            "explanation": mastery.explanation,
            # Concepts the grader reported as missing, most frequent first (topic name excluded).
            "missed_concepts": [
                {"concept": concept, "count": count} for concept, count in missed.most_common(5)
            ],
            "history": [
                {"quiz_id": item.quiz_id, "completed_at": _iso(item.completed_at),
                 "percentage": round(item.percentage, 1), "questions": item.questions,
                 "wrong": item.wrong}
                for item in results
            ],
        }

    def get_profile(self, student_id: str, course_id: str | None = None) -> dict:
        with self.session_factory() as session:
            rows = self._rows(session, student_id, course_id)
            results = self.topic_results(session, student_id, course_id)

        quizzes: dict[str, dict] = {}
        correct = 0
        for answer, _question, quiz in rows:
            entry = quizzes.setdefault(quiz.id, {
                "quiz_id": quiz.id, "course_id": quiz.course_id, "title": quiz.title,
                "completed_at": _iso(quiz.completed_at), "earned": 0.0, "possible": 0.0,
                "questions": 0,
            })
            entry["earned"] += answer.score
            entry["possible"] += answer.max_score
            entry["questions"] += 1
            correct += bool(answer.is_correct)
        quiz_history = [
            {"quiz_id": q["quiz_id"], "course_id": q["course_id"], "title": q["title"],
             "completed_at": q["completed_at"], "questions": q["questions"],
             "percentage": round(q["earned"] / q["possible"] * 100, 1) if q["possible"] else 0.0}
            for q in quizzes.values()
        ]

        topics = [self.topic_summary(course, topic, history) for (course, topic), history in results.items()]
        topics.sort(key=lambda item: (STATUS_PRIORITY.index(item["status"]) if item["status"] in STATUS_PRIORITY else len(STATUS_PRIORITY),
                                      item["mastery_score"]))
        total_questions = len(rows)
        return {
            "student_id": student_id,
            "course_id": course_id,
            "totals": {
                "quizzes_completed": len(quiz_history),
                "questions_answered": total_questions,
                "correct_answers": correct,
                "overall_percentage": round(
                    sum(q["earned"] for q in quizzes.values())
                    / sum(q["possible"] for q in quizzes.values()) * 100, 1
                ) if quizzes else 0.0,
            },
            "topics": topics,
            "attention_topics": [
                {"course_id": item["course_id"], "topic": item["topic"]}
                for item in topics if item["needs_attention"]
            ],
            "quiz_history": quiz_history,
        }
