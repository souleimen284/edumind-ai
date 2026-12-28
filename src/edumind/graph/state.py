"""Typed state for the conversational tutor graph."""

from typing import Annotated, Any, Literal

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages
from typing_extensions import TypedDict

Intent = Literal[
    "QUESTION", "FOLLOW_UP", "SUMMARIZE", "COMPARE", "CLARIFY", "GENERAL",
    "GENERATE_QUIZ", "GET_PROGRESS", "GET_RECOMMENDATIONS", "EXPLAIN_WRONG_ANSWER",
]


class TutorState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    course_id: str
    current_question: str
    standalone_question: str
    intent: Intent
    retrieved_documents: list[dict[str, Any]]
    answer: str
    sources: list[dict[str, Any]]
    insufficient_context: bool
    student_id: str
    student_context: dict[str, Any]
    adaptation: dict[str, Any]
    thread_id: str
    guardrail: dict[str, Any]      # status ok|warning|rejected|failed, category, notes, retries
    draft: dict[str, Any]          # raw model reply and its validation results (internal)
    retry_count: int
    guard_retry: bool
    guard_feedback: str
    help_level: int                # hint mode for this turn: 0 off, 1 small hint, 2 bigger hint, 3 full solution
    help_question: str             # the exercise the current hints are about
    help_hints: list[str]          # hints already given for it
    hint: dict[str, Any] | None    # {"level": n} returned to the client
