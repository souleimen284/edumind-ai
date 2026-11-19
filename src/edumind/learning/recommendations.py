"""Evidence-based study recommendations built from the student's learning profile.

Every recommendation comes from a topic the student has actually been assessed on, and
carries the evidence that triggered it (`reason`, `evidence`). A student with no quiz
history gets no recommendations: nothing is invented. Course pages for review come from
the existing hybrid retriever (BM25 + vector search + RRF).
"""

from .analytics import (
    CONSISTENTLY_LOW, IMPROVING, INSUFFICIENT_DATA, ISOLATED_MISTAKES, NEEDS_PRACTICE,
    REGRESSING, REPEATED_MISTAKES, SINGLE_MISTAKE, STRONG, WEAK,
    difficulty_for_level,
)
from .profile import ProfileService

PRIORITY_ORDER = {"high": 0, "medium": 1, "low": 2}
EXCERPT_CHARACTERS = 300

# Recommendation types.
REVIEW_AND_PRACTICE = "review_and_practice"
REVIEW_CONCEPTS = "review_concepts"
QUICK_REVIEW = "quick_review"
KEEP_PRACTISING = "keep_practising"
ADVANCE = "advance"
COLLECT_MORE_EVIDENCE = "collect_more_evidence"
_TYPES_WITH_SOURCES = {REVIEW_AND_PRACTICE, REVIEW_CONCEPTS, QUICK_REVIEW}


def _stronger(first: str, second: str) -> str:
    return first if PRIORITY_ORDER[first] <= PRIORITY_ORDER[second] else second


def _history_phrase(topic_summary: dict) -> str:
    """'latest 80% vs 20% earlier' when the topic has at least two quizzes."""
    history = topic_summary["history"]
    if len(history) < 2:
        return ""
    earlier = sum(item["percentage"] for item in history[:-1]) / (len(history) - 1)
    return f"latest {history[-1]['percentage']:.0f}% vs {earlier:.0f}% earlier"


class RecommendationService:
    def __init__(self, profiles: ProfileService, retriever=None,
                 sources_per_topic: int = 3, max_topics_with_sources: int = 5) -> None:
        self.profiles = profiles
        self.retriever = retriever
        self.sources_per_topic = sources_per_topic
        self.max_topics_with_sources = max_topics_with_sources

    def recommend(self, student_id: str, course_id: str | None = None, limit: int = 10) -> list[dict]:
        profile = self.profiles.get_profile(student_id, course_id)
        items = [self._for_topic(student_id, topic) for topic in profile["topics"]]
        items.sort(key=lambda item: (PRIORITY_ORDER[item["priority"]], item["evidence"]["mastery_score"]))
        items = items[:max(limit, 0)]
        with_sources = 0
        for item in items:
            if item["type"] in _TYPES_WITH_SOURCES and with_sources < self.max_topics_with_sources:
                item["sources"] = self._sources(item)
                with_sources += 1
        return items

    # -- rules ---------------------------------------------------------------

    def _for_topic(self, student_id: str, summary: dict) -> dict:
        topic, status, level = summary["topic"], summary["status"], summary["mastery_level"]
        concepts = [entry["concept"] for entry in summary["missed_concepts"]]
        concept_text = ", ".join(concepts[:3])
        trend = _history_phrase(summary)

        if status == CONSISTENTLY_LOW:
            kind, priority = REVIEW_AND_PRACTICE, "high"
            text = (f"Revisit the fundamentals of {topic}: every quiz so far was below 50%. "
                    "Read the course pages below, then take an easy targeted quiz.")
        elif status == REGRESSING:
            kind, priority = REVIEW_AND_PRACTICE, "high"
            text = (f"Your results in {topic} dropped recently ({trend}). "
                    "Review the course pages below, then retake a targeted quiz.")
        elif status == REPEATED_MISTAKES:
            kind = REVIEW_CONCEPTS
            priority = "high" if level in {WEAK, NEEDS_PRACTICE} else "medium"
            text = (f"You keep making mistakes in {topic}"
                    + (f", especially on: {concept_text}" if concept_text else "")
                    + ". Review these points, then practise with a targeted quiz.")
        elif status == ISOLATED_MISTAKES:
            kind, priority = REVIEW_CONCEPTS, "medium"
            text = (f"You missed several {topic} questions in one quiz"
                    + (f" (concepts: {concept_text})" if concept_text else "")
                    + ". Review them before moving on; a second attempt will show whether it is a pattern.")
        elif status == SINGLE_MISTAKE:
            kind, priority = QUICK_REVIEW, "low"
            text = f"You made one mistake in {topic} so far. A quick review of that point is enough."
        elif status == IMPROVING:
            kind = KEEP_PRACTISING
            priority = "medium" if level in {WEAK, NEEDS_PRACTICE} else "low"
            text = (f"You are improving in {topic} ({trend}). "
                    "Keep going with a revision quiz to lock in the progress.")
        elif status == INSUFFICIENT_DATA:
            kind, priority = COLLECT_MORE_EVIDENCE, "low"
            text = (f"Answer a few more questions on {topic} so your level can be measured "
                    f"({summary['questions_answered']} answered so far).")
        elif level == STRONG:  # on_track
            kind, priority = ADVANCE, "low"
            text = f"Strong performance in {topic}. Try advanced application problems or move to a new topic."
        else:  # on_track but not yet strong
            kind, priority = KEEP_PRACTISING, "low"
            text = f"Steady progress in {topic}. Keep practising with a revision quiz."

        # The mastery level can raise (never lower) the priority a status alone would give.
        if level == WEAK:
            priority = _stronger(priority, "high")
        elif level == NEEDS_PRACTICE:
            priority = _stronger(priority, "medium")

        return {
            "priority": priority,
            "type": kind,
            "course_id": summary["course_id"],
            "topic": topic,
            "recommendation": text,
            "reason": self._reason(summary, trend, concept_text),
            "evidence": {
                "mastery_score": summary["mastery_score"],
                "mastery_level": level,
                "status": status,
                "flags": summary["flags"],
                "confidence": summary["confidence"],
                "questions_answered": summary["questions_answered"],
                "quizzes_taken": summary["quizzes_taken"],
                "missed_concepts": summary["missed_concepts"],
            },
            "suggested_difficulty": difficulty_for_level(level),
            "actions": self._actions(student_id, summary, kind),
            "sources": [],
        }

    @staticmethod
    def _reason(summary: dict, trend: str, concept_text: str) -> str:
        parts = [
            f"Mastery {summary['mastery_score']:.0f}% ({summary['mastery_level']}, "
            f"{summary['confidence']} confidence) from {summary['quizzes_taken']} quiz(zes) "
            f"and {summary['questions_answered']} answer(s)"
        ]
        if trend:
            parts.append(trend)
        if summary["flags"]:
            parts.append("flags: " + ", ".join(summary["flags"]))
        if concept_text:
            parts.append(f"missed concepts: {concept_text}")
        return "; ".join(parts) + "."

    @staticmethod
    def _actions(student_id: str, summary: dict, kind: str) -> list[dict]:
        actions: list[dict] = []
        if kind in _TYPES_WITH_SOURCES:
            actions.append({"type": "review_topic", "topic": summary["topic"]})
        if kind == ADVANCE:
            question_types = ["mcq", "true_false", "short_answer"]
            count = 5
        else:
            question_types = ["mcq", "true_false"]
            count = 3 if kind in {QUICK_REVIEW, COLLECT_MORE_EVIDENCE} else 5
        actions.append({
            "type": "generate_quiz",
            "endpoint": "POST /quizzes/generate",
            # Difficulty is deliberately omitted: the adaptive engine picks it from mastery.
            "request": {
                "student_id": student_id, "course_id": summary["course_id"],
                "topic": summary["topic"], "question_count": count,
                "question_types": question_types,
            },
        })
        return actions

    # -- grounding in course material -----------------------------------------

    def _sources(self, item: dict) -> list[dict]:
        if self.retriever is None:
            return []
        concepts = [entry["concept"] for entry in item["evidence"]["missed_concepts"][:2]]
        query = " ".join([item["topic"], *concepts])
        try:
            results = self.retriever.retrieve(query, item["course_id"], self.sources_per_topic)
        except Exception:  # retrieval problems must not hide a recommendation the data supports
            return []
        return [
            {"filename": result.source_filename, "page_number": result.page_number,
             "relevant_excerpt": result.text[:EXCERPT_CHARACTERS]}
            for result in results
        ]
