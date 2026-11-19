"""Graph nodes that connect the tutor to the student's learning profile.

Each node has one job and delegates the real work to a service:

- load_student_context   read the profile (no LLM)
- personalize            choose the teaching style for the topic being asked about (no LLM)
- show_progress          summarize progress (no LLM)
- recommend              present evidence-based recommendations (no LLM)
- generate_quiz          create an adaptive quiz through QuizService
- explain_wrong_answer   review the student's recent mistakes from stored data (no LLM)

Answers to learning requests are built from stored data, so they are deterministic and can
be checked against the database rather than trusted to a model.
"""

import re
from typing import Any

from langchain_core.messages import AIMessage

from edumind.learning.schemas import QuizGenerateRequest

from .adaptation import NOT_PERSONALIZED, build_adaptation, find_focus_topic
from .state import TutorState

_STATUS_PHRASES = {
    "consistently_low": "consistently low",
    "regressing": "getting worse",
    "improving": "improving",
    "repeated_mistakes": "repeated mistakes",
    "isolated_mistakes": "several mistakes in one quiz",
    "single_mistake": "one mistake so far",
    "on_track": "on track",
    "insufficient_data": "not enough answers yet",
}

_QUIZ_TOPIC = re.compile(r"\b(?:on|about|sur)\s+(?:the\s+|le\s+|la\s+|les\s+)?(.+?)[\s.?!]*$", re.IGNORECASE)
_MAX_TOPIC_CHARACTERS = 60


def _reply(answer: str, sources: list[dict[str, Any]] | None = None) -> TutorState:
    return {
        "answer": answer,
        "sources": sources or [],
        "insufficient_context": False,
        "messages": [AIMessage(content=answer)],
    }


def format_progress(profile: dict) -> str:
    if not profile["topics"]:
        return ("You have not completed any quizzes yet, so there is no progress to show. "
                "Ask me for a quiz to get started.")
    totals = profile["totals"]
    lines = [
        f"You have completed {totals['quizzes_completed']} quiz(zes) and answered "
        f"{totals['questions_answered']} question(s), scoring {totals['overall_percentage']:.0f}% overall.",
        "Your topics, most urgent first:",
    ]
    for item in profile["topics"][:6]:
        lines.append(
            f"- {item['topic']}: {item['mastery_level'].replace('_', ' ')} "
            f"({item['mastery_score']:.0f}%), {_STATUS_PHRASES.get(item['status'], item['status'])}"
        )
    if profile["attention_topics"]:
        names = ", ".join(entry["topic"] for entry in profile["attention_topics"][:5])
        lines.append(f"Topics that need attention: {names}.")
    return "\n".join(lines)


def format_recommendations(recommendations: list[dict]) -> tuple[str, list[dict]]:
    if not recommendations:
        return ("I have no quiz history for you yet, so I cannot base a recommendation on your "
                "results. Take a quiz first and I will tell you what to review."), []
    lines = ["Here is what I suggest, based on your results:"]
    sources: list[dict] = []
    seen: set[tuple[str, int]] = set()
    for item in recommendations[:3]:
        lines.append(f"- [{item['priority']}] {item['recommendation']}")
        lines.append(f"  Why: {item['reason']}")
        pages = []
        for source in item["sources"]:
            key = (source["filename"], source["page_number"])
            pages.append(f"{source['filename']} p.{source['page_number']}")
            if key not in seen:
                seen.add(key)
                sources.append(source)
        if pages:
            lines.append("  Review: " + ", ".join(pages))
    return "\n".join(lines), sources


def format_mistakes(mistakes: list[dict]) -> tuple[str, list[dict]]:
    if not mistakes:
        return ("I do not see any wrong answers in your quiz history, so there is nothing to "
                "review. Keep it up!"), []
    lines = ["Here are your most recent mistakes:"]
    sources = []
    for number, item in enumerate(mistakes, start=1):
        lines.append(f"{number}. {item['question_text']}")
        lines.append(f"   Your answer: {item['submitted_answer'] or '(no answer)'}")
        lines.append(f"   Correct answer: {item['correct_answer']}")
        lines.append(f"   Why: {item['explanation']}")
        lines.append(f"   See: {item['source_filename']}, page {item['source_page']}")
        sources.append({"filename": item["source_filename"], "page_number": item["source_page"],
                        "relevant_excerpt": item["explanation"]})
    return "\n".join(lines), sources


def format_quiz(quiz: dict) -> str:
    article = "an" if quiz["difficulty"] == "easy" else "a"
    lines = [f"I created {article} {quiz['difficulty']} quiz for you: {quiz['title']} (id: {quiz['id']}).",
             quiz["difficulty_reason"], ""]
    for number, item in enumerate(quiz["questions"], start=1):
        lines.append(f"{number}. {item['question_text']}")
        for option in item["options"]:
            lines.append(f"   - {option}")
    lines.append("")
    lines.append(f"Submit your answers with POST /quizzes/{quiz['id']}/submit.")
    return "\n".join(lines)


def quiz_topic_from_message(message: str) -> str | None:
    """'give me a quiz on limits' -> 'limits'. None when the message names no topic."""
    match = _QUIZ_TOPIC.search(message.strip())
    topic = match.group(1).strip() if match else ""
    return topic[:_MAX_TOPIC_CHARACTERS] if topic else None


class LearningNodes:
    def __init__(self, service=None) -> None:
        self.service = service  # a QuizService; attached later when the app wires everything up

    def load_student_context(self, state: TutorState) -> TutorState:
        student_id = (state.get("student_id") or "").strip()
        if not student_id or self.service is None:
            return {"student_context": {"available": False}}
        profile = self.service.profile(student_id, state["course_id"])
        return {"student_context": {
            "available": True,
            "student_id": student_id,
            "totals": profile["totals"],
            "attention_topics": profile["attention_topics"],
            "topics": [
                {key: item[key] for key in (
                    "topic", "mastery_level", "mastery_score", "status", "flags",
                    "confidence", "missed_concepts")}
                for item in profile["topics"]
            ],
        }}

    def personalize(self, state: TutorState) -> TutorState:
        context = state.get("student_context") or {}
        if not context.get("available"):
            return {"adaptation": dict(NOT_PERSONALIZED)}
        question = state.get("standalone_question") or state["current_question"]
        focus = find_focus_topic(context["topics"], question)
        return {"adaptation": build_adaptation(focus) if focus else dict(NOT_PERSONALIZED)}

    def show_progress(self, state: TutorState) -> TutorState:
        profile = self.service.profile(state["student_id"].strip(), state["course_id"])
        return _reply(format_progress(profile))

    def recommend(self, state: TutorState) -> TutorState:
        recommendations = self.service.recommendations(state["student_id"].strip(), state["course_id"], 3)
        answer, sources = format_recommendations(recommendations)
        return _reply(answer, sources)

    def generate_quiz(self, state: TutorState) -> TutorState:
        message = state["current_question"]
        topic = quiz_topic_from_message(message)
        if topic is None:
            context = state.get("student_context") or {}
            focus = find_focus_topic(context.get("topics", []), message)
            topic = focus["topic"] if focus else None
        request = QuizGenerateRequest(
            student_id=state["student_id"].strip(), course_id=state["course_id"], topic=topic,
            question_count=5, question_types=["mcq", "true_false"],
        )
        try:
            quiz = self.service.generate(request)
        except (ValueError, RuntimeError):
            return _reply("I could not create a quiz right now. Please try again in a moment.")
        sources = [{"filename": item["source_filename"], "page_number": item["source_page"],
                    "relevant_excerpt": item["question_text"]} for item in quiz["questions"]]
        return _reply(format_quiz(quiz), sources)

    def explain_wrong_answer(self, state: TutorState) -> TutorState:
        mistakes = self.service.recent_mistakes(state["student_id"].strip(), state["course_id"], 3)
        answer, sources = format_mistakes(mistakes)
        return _reply(answer, sources)
