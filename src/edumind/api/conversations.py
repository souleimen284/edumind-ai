"""Conversation endpoints."""

from fastapi import APIRouter, HTTPException

from .schemas import (
    ConversationCreateRequest,
    ConversationCreateResponse,
    HistoryResponse,
    MessageRequest,
    TutorMessageResponse,
)


def _public_guardrail(guardrail: dict | None) -> dict | None:
    """Only outcome fields reach the client: no rule names, prompts or settings."""
    if not guardrail:
        return None
    return {
        "status": guardrail.get("status", "ok"), "category": guardrail.get("category"),
        "notes": [note for note in guardrail.get("notes", []) if note in PUBLIC_NOTES],
        "retries": guardrail.get("retries", 0),
    }


# Note codes safe to show a student (rule names of the injection detector are deliberately excluded).
PUBLIC_NOTES = {"invalid_citation", "missing_citation", "unsupported_citation", "formula_not_in_context",
                "unreliable_page", "malformed_latex", "truncated", "embedded_instructions", "missing_provenance",
                "no_page", "empty_text"}


def create_router(service) -> APIRouter:
    router = APIRouter(prefix="/conversations", tags=["conversations"])

    @router.post("", response_model=ConversationCreateResponse)
    def create_conversation(request: ConversationCreateRequest):
        try:
            conversation_id = service.create(request.course_id)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return ConversationCreateResponse(
            conversation_id=conversation_id, course_id=request.course_id
        )

    @router.post("/{conversation_id}/messages", response_model=TutorMessageResponse)
    def send_message(conversation_id: str, request: MessageRequest):
        try:
            state = service.send(
                conversation_id, request.course_id, request.message, request.student_id, request.help_level or 0
            )
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        except RuntimeError as error:  # the language model (Groq or Gemini) could not be reached or answered
            raise HTTPException(status_code=502, detail=str(error)) from error
        return TutorMessageResponse(
            conversation_id=conversation_id,
            answer=state.get("answer", ""),
            sources=state.get("sources", []),
            insufficient_context=bool(state.get("insufficient_context", False)),
            guardrail=_public_guardrail(state.get("guardrail")),
            hint=state.get("hint"),
            personalization=(
                state["adaptation"] if (state.get("adaptation") or {}).get("personalized") else None
            ),
        )

    @router.get("/{conversation_id}/history", response_model=HistoryResponse)
    def get_history(conversation_id: str):
        return HistoryResponse(
            conversation_id=conversation_id,
            messages=service.history(conversation_id),
        )

    @router.delete("/{conversation_id}", status_code=204)
    def delete_conversation(conversation_id: str):
        service.delete(conversation_id)

    return router
