"""Explicit conditional routing for tutor intents."""

from .state import TutorState


LEARNING_NODES = {
    "GENERATE_QUIZ": "generate_quiz",
    "GET_PROGRESS": "show_progress",
    "GET_RECOMMENDATIONS": "recommend",
    "EXPLAIN_WRONG_ANSWER": "explain_wrong_answer",
}


def route_after_input(state: TutorState) -> str:
    return "reject" if (state.get("guardrail") or {}).get("status") == "rejected" else "classify_intent"


def route_after_context_guard(state: TutorState) -> str:
    """No usable passage: answer without a model call (insufficient context or invalid retrieved data)."""
    return "personalize" if state.get("retrieved_documents") else "no_context"


def route_after_validation(state: TutorState) -> str:
    """One bounded regeneration at most (the node sets guard_retry only while retries remain)."""
    return "regenerate" if state.get("guard_retry") else "deliver"


def route_after_intent(state: TutorState) -> str:
    if state["intent"] == "GENERAL":
        return "general"
    if state["intent"] in LEARNING_NODES:
        # Without a known student (or without the learning service) these requests keep the
        # original behaviour: a pointer to the matching API endpoint.
        if (state.get("student_context") or {}).get("available"):
            return LEARNING_NODES[state["intent"]]
        return "learning_request"
    return "contextualize"


def route_after_contextualization(state: TutorState) -> str:
    return {
        "SUMMARIZE": "summarize",
        "COMPARE": "compare",
        "CLARIFY": "clarify",
    }.get(state["intent"], "explanation")
