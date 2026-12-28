"""SQLAlchemy persistence models for Milestone 4."""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Student(Base):
    __tablename__ = "students"
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    name: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Quiz(Base):
    __tablename__ = "quizzes"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    student_id: Mapped[str] = mapped_column(ForeignKey("students.id"), index=True)
    course_id: Mapped[str] = mapped_column(String(128), index=True)
    title: Mapped[str] = mapped_column(String(300))
    topic: Mapped[str | None] = mapped_column(String(300))
    difficulty: Mapped[str] = mapped_column(String(20))
    question_count: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime)
    questions: Mapped[list["QuizQuestion"]] = relationship(
        back_populates="quiz", cascade="all, delete-orphan"
    )


class QuizQuestion(Base):
    __tablename__ = "quiz_questions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    quiz_id: Mapped[str] = mapped_column(ForeignKey("quizzes.id"), index=True)
    question_text: Mapped[str] = mapped_column(Text)
    question_type: Mapped[str] = mapped_column(String(20))
    topic: Mapped[str] = mapped_column(String(300))
    difficulty: Mapped[str] = mapped_column(String(20))
    options_json: Mapped[str | None] = mapped_column(Text)
    expected_answer: Mapped[str] = mapped_column(Text)
    explanation: Mapped[str] = mapped_column(Text)
    correct_option: Mapped[str | None] = mapped_column(String(300))
    source_filename: Mapped[str] = mapped_column(String(300))
    source_page: Mapped[int] = mapped_column(Integer)
    quiz: Mapped[Quiz] = relationship(back_populates="questions")
    answers: Mapped[list["StudentAnswer"]] = relationship(
        back_populates="question", cascade="all, delete-orphan"
    )


class StudentAnswer(Base):
    __tablename__ = "student_answers"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    quiz_question_id: Mapped[str] = mapped_column(ForeignKey("quiz_questions.id"))
    student_id: Mapped[str] = mapped_column(ForeignKey("students.id"), index=True)
    submitted_answer: Mapped[str] = mapped_column(Text)
    score: Mapped[float] = mapped_column(Float)
    max_score: Mapped[float] = mapped_column(Float)
    feedback: Mapped[str] = mapped_column(Text)
    missing_concepts: Mapped[str] = mapped_column(Text, default="[]")
    is_correct: Mapped[bool] = mapped_column(Boolean)
    submitted_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    question: Mapped[QuizQuestion] = relationship(back_populates="answers")


class MistakeReview(Base):
    """A "try again" from the mistake notebook. Kept apart from StudentAnswer so it never changes mastery."""

    __tablename__ = "mistake_reviews"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    quiz_question_id: Mapped[str] = mapped_column(ForeignKey("quiz_questions.id"), index=True)
    student_id: Mapped[str] = mapped_column(ForeignKey("students.id"), index=True)
    submitted_answer: Mapped[str] = mapped_column(Text)
    score: Mapped[float] = mapped_column(Float)
    is_correct: Mapped[bool] = mapped_column(Boolean)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class QuizHint(Base):
    """A hint shown for a question before the quiz was submitted."""

    __tablename__ = "quiz_hints"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    quiz_question_id: Mapped[str] = mapped_column(ForeignKey("quiz_questions.id"), index=True)
    level: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    __table_args__ = (UniqueConstraint("quiz_question_id", "level"),)


class StudyLesson(Base):
    """The lesson written for a student on a weak topic (JSON), reused until they answer new questions on it."""

    __tablename__ = "study_lessons"
    student_id: Mapped[str] = mapped_column(ForeignKey("students.id"), primary_key=True)
    course_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    topic: Mapped[str] = mapped_column(String(300), primary_key=True)
    answers_seen: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class TopicProgress(Base):
    __tablename__ = "topic_progress"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    student_id: Mapped[str] = mapped_column(ForeignKey("students.id"), index=True)
    course_id: Mapped[str] = mapped_column(String(128), index=True)
    topic: Mapped[str] = mapped_column(String(300))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    total_earned_points: Mapped[float] = mapped_column(Float, default=0)
    total_possible_points: Mapped[float] = mapped_column(Float, default=0)
    average_score: Mapped[float] = mapped_column(Float, default=0)
    mastery_level: Mapped[str] = mapped_column(String(30), default="needs_practice")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    __table_args__ = (UniqueConstraint("student_id", "course_id", "topic"),)
