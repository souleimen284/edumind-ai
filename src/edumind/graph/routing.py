"""Explicit conditional routing for tutor intents."""

from .state import TutorState


def route_after_intent(state: TutorState) -> str:
    if state["intent"] == "GENERAL":
        return "general"
    if state["intent"] in {
        "GENERATE_QUIZ", "GET_PROGRESS", "GET_RECOMMENDATIONS", "EXPLAIN_WRONG_ANSWER",
    }:
        return "learning_request"
    return "contextualize"


def route_after_contextualization(state: TutorState) -> str:
    return {
        "SUMMARIZE": "summarize",
        "COMPARE": "compare",
        "CLARIFY": "clarify",
    }.get(state["intent"], "explanation")
