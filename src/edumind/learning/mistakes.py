"""Mistake notebook: every question a student got wrong, with a "try again" that does not touch mastery.

A retry comes after the student has seen the explanation, so it says little about what they knew. It is stored in its
own table and never enters quiz results, progress or mastery.
"""

import json
from datetime import datetime
from uuid import uuid4

from sqlalchemy import select

from .models import MistakeReview, Quiz, QuizQuestion, StudentAnswer


class MistakeService:
    def __init__(self, session_factory, evaluate) -> None:
        self.session_factory = session_factory
        self.evaluate = evaluate  # QuizService._evaluate: the same grading as a real quiz

    @staticmethod
    def _wrong_answers(student_id: str):
        return (
            select(StudentAnswer, QuizQuestion, Quiz)
            .join(QuizQuestion, StudentAnswer.quiz_question_id == QuizQuestion.id)
            .join(Quiz, QuizQuestion.quiz_id == Quiz.id)
            .where(Quiz.student_id == student_id, StudentAnswer.student_id == student_id,
                   StudentAnswer.is_correct.is_(False))
        )

    def list(self, student_id: str, course_id: str | None = None) -> dict:
        """Questions still to review first, then the fixed ones; newest quiz first, in the order of the quiz."""
        statement = self._wrong_answers(student_id).order_by(
            Quiz.completed_at.desc(), StudentAnswer.submitted_at, StudentAnswer.id)
        if course_id:
            statement = statement.where(Quiz.course_id == course_id)
        with self.session_factory() as session:
            rows = session.execute(statement).all()
            reviews: dict[str, list[MistakeReview]] = {}
            for review in session.scalars(select(MistakeReview).where(MistakeReview.student_id == student_id)
                                          .order_by(MistakeReview.reviewed_at, MistakeReview.id)):
                reviews.setdefault(review.quiz_question_id, []).append(review)
        items = []
        for answer, question, quiz in rows:
            tries = reviews.get(question.id, [])
            items.append({
                "question_id": question.id, "quiz_id": quiz.id, "course_id": quiz.course_id,
                "quiz_title": quiz.title, "topic": question.topic, "difficulty": question.difficulty,
                "question_text": question.question_text, "question_type": question.question_type,
                "options": json.loads(question.options_json or "[]"),
                "your_answer": answer.submitted_answer,
                "correct_answer": question.correct_option or question.expected_answer,
                "explanation": question.explanation, "feedback": answer.feedback,
                "source_filename": question.source_filename, "source_page": question.source_page,
                "answered_at": answer.submitted_at.isoformat(),
                "tries": len(tries), "fixed": bool(tries and tries[-1].is_correct),
            })
        items.sort(key=lambda item: item["fixed"])  # stable: keeps that order inside each group
        fixed = sum(item["fixed"] for item in items)
        return {"to_review": len(items) - fixed, "fixed": fixed, "mistakes": items}

    def retry(self, student_id: str, question_id: str, answer: str) -> dict:
        with self.session_factory() as session:
            row = session.execute(self._wrong_answers(student_id).where(QuizQuestion.id == question_id)).first()
        if row is None:
            raise LookupError("Mistake not found")
        question = row[1]
        submitted = answer.strip()
        evaluation = self.evaluate(question, submitted)  # may call the model: no database transaction is open here
        with self.session_factory.begin() as session:
            session.add(MistakeReview(
                id=str(uuid4()), quiz_question_id=question_id, student_id=student_id, submitted_answer=submitted,
                score=evaluation["score"], is_correct=evaluation["is_correct"], reviewed_at=datetime.utcnow(),
            ))
        return {"question_id": question_id, "fixed": evaluation["is_correct"], "score": evaluation["score"],
                "max_score": evaluation["max_score"],
                # A wrong retry must not reveal the answer: the student opens the explanation when they want it.
                "feedback": evaluation["feedback"]
                if evaluation["is_correct"] or question.question_type == "short_answer" else ""}
