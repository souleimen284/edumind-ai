"""The list of students: add one by name, and find them again without remembering an id."""

import re
import unicodedata
from uuid import uuid4

from sqlalchemy import func, select

from .models import Quiz, Student
from .report import _utc


class DuplicateStudentError(ValueError):
    """A student with this name already exists."""


def _clean(name: str) -> str:
    return re.sub(r"\s+", " ", name).strip()


def student_id_for(name: str, taken: set[str]) -> str:
    """A readable id from the name ("Amine Ben Salah" -> "amine-ben-salah"), with a number when it is taken."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:60] or f"student-{uuid4().hex[:8]}"  # e.g. a name in Arabic
    candidate, number = base, 2
    while candidate in taken:
        candidate, number = f"{base}-{number}", number + 1
    return candidate


class StudentService:
    def __init__(self, session_factory) -> None:
        self.session_factory = session_factory

    def list(self) -> list[dict]:
        """Every student in alphabetical order. Those created before names existed are shown by their id."""
        with self.session_factory() as session:
            rows = session.execute(
                select(Student.id, Student.name, func.count(Quiz.id), func.count(Quiz.completed_at),
                       func.max(func.coalesce(Quiz.completed_at, Quiz.created_at)))
                .outerjoin(Quiz, Quiz.student_id == Student.id).group_by(Student.id, Student.name)
            ).all()
        students = [{"student_id": student_id, "name": name or student_id, "quizzes": total, "completed": done, "last_active": _utc(when)}
                    for student_id, name, total, done, when in rows]
        return sorted(students, key=lambda student: (student["name"].casefold(), student["student_id"]))

    def add(self, name: str) -> dict:
        name = _clean(name)
        if not name:
            raise ValueError("Enter the student's name.")
        with self.session_factory.begin() as session:
            existing = session.execute(select(Student.id, Student.name)).all()
            if name.casefold() in {_clean(other or student_id).casefold() for student_id, other in existing}:
                raise DuplicateStudentError(f"{name} is already in the list. Choose them, or add the family name to tell them apart.")
            student = Student(id=student_id_for(name, {student_id for student_id, _ in existing}), name=name)
            session.add(student)
            return {"student_id": student.id, "name": name, "quizzes": 0, "completed": 0, "last_active": None}
