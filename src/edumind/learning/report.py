"""Progress report of one student, in one course or all of them: dated quiz results and progress through the chapters of the book.

Everything comes from stored answers; nothing is estimated by a model. Dates are sent in UTC and the browser groups
them by day, because "Monday" depends on where the student lives.
"""

import re
from collections import Counter, defaultdict

from sqlalchemy import select

from .models import MistakeReview, Quiz, QuizQuestion

_SEPARATOR = "\x04"  # some books print "Part <separator> Chapter" in the page banner
_MIN_CHAPTER_PAGES = 3  # a title seen on one or two pages is a misread banner, not a chapter


def _utc(value) -> str | None:
    return value.isoformat(timespec="seconds") + "Z" if value else None


def _spaces(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip(" –-")


def chapter_name(title: str, parts: set[str]) -> str:
    """The chapter alone, without the name of the part of the book printed before it."""
    if _SEPARATOR in title:
        return _spaces(title.rsplit(_SEPARATOR, 1)[1])
    name = _spaces(title)
    for part in parts:
        if name.startswith(part + " ") and len(name) > len(part) + 3:
            return name[len(part) + 1:]
    return re.sub(r"^(\w+) (?=\1\b)", "", name)


def book_chapters(documents) -> list[dict]:
    """Chapters in book order, each with the pages it covers. Empty when the course has no chapter titles."""
    titles_by_page: dict[tuple[str, int], Counter] = defaultdict(Counter)
    for document in documents:
        title, page = document.metadata.get("chapter_title"), document.metadata.get("page_number")
        if title and page:
            titles_by_page[(document.metadata.get("source_filename", ""), int(page))][str(title)] += 1
    parts = {_spaces(t.rsplit(_SEPARATOR, 1)[0]) for titles in titles_by_page.values() for t in titles if _SEPARATOR in t}
    pages: dict[tuple[str, str], set[int]] = defaultdict(set)
    for (filename, page), titles in titles_by_page.items():
        pages[(filename, chapter_name(titles.most_common(1)[0][0], parts))].add(page)
    chapters = [{"title": name, "filename": filename, "pages": numbers} for (filename, name), numbers in pages.items()
                if name and len(numbers) >= _MIN_CHAPTER_PAGES]
    return sorted(chapters, key=lambda chapter: (chapter["filename"], min(chapter["pages"])))


def next_chapters(chapters: list[dict], limit: int = 2) -> list[str]:
    """Chapters to start: those that follow the furthest one already practised, then any earlier one that was skipped."""
    practised = [index for index, chapter in enumerate(chapters) if chapter["questions"]]
    start = max(practised) + 1 if practised else 0
    order = [*range(start, len(chapters)), *range(start)]
    return [chapters[index]["title"] for index in order if not chapters[index]["questions"]][:limit]


class ReportService:
    def __init__(self, session_factory, profiles) -> None:
        self.session_factory = session_factory
        self.profiles = profiles

    def report(self, student_id: str, course_id: str | None = None, documents=()) -> dict:
        with self.session_factory() as session:
            rows = self.profiles._rows(session, student_id, course_id)
            review_query = (
                select(MistakeReview.reviewed_at, MistakeReview.is_correct)
                .join(QuizQuestion, MistakeReview.quiz_question_id == QuizQuestion.id)
                .join(Quiz, QuizQuestion.quiz_id == Quiz.id)
                .where(MistakeReview.student_id == student_id)
                .order_by(MistakeReview.reviewed_at)
            )
            if course_id:
                review_query = review_query.where(Quiz.course_id == course_id)
            reviews = session.execute(review_query).all()
        quizzes: dict[str, dict] = {}
        chapters = [{**chapter, "questions": 0, "correct": 0} for chapter in book_chapters(documents)]
        for answer, question, quiz in rows:
            entry = quizzes.setdefault(quiz.id, {
                "quiz_id": quiz.id, "title": quiz.title, "topic": quiz.topic, "difficulty": quiz.difficulty,
                "completed_at": _utc(quiz.completed_at), "questions": 0, "correct": 0, "earned": 0.0, "possible": 0.0,
            })
            entry["questions"] += 1
            entry["correct"] += bool(answer.is_correct)
            entry["earned"] += answer.score
            entry["possible"] += answer.max_score
            for chapter in chapters:
                if question.source_page in chapter["pages"] and question.source_filename == chapter["filename"]:
                    chapter["questions"] += 1
                    chapter["correct"] += bool(answer.is_correct)
                    break
        for entry in quizzes.values():
            earned, possible = entry.pop("earned"), entry.pop("possible")
            entry["percentage"] = round(earned / possible * 100, 1) if possible else 0.0
        upcoming = next_chapters(chapters)
        return {
            "student_id": student_id, "course_id": course_id, "quizzes": list(quizzes.values()),
            "reviews": [{"reviewed_at": _utc(when), "fixed": bool(fixed)} for when, fixed in reviews],
            "chapters": [{"title": c["title"], "filename": c["filename"], "first_page": min(c["pages"]),
                          "questions": c["questions"], "correct": c["correct"]} for c in chapters],
            "next_chapters": upcoming,
        }
