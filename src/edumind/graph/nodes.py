"""Specialized LangGraph tutor nodes."""

import json
import logging
import re
from typing import Any

from langchain_core.messages import AIMessage

from edumind.rag.context_builder import build_context
from edumind.math.tutoring import (
    build_math_context, check_math_answer, format_check_notes, is_math_results, math_tutor_prompt,
)
from edumind.rag.jsonutil import loads_lenient
from edumind.rag.providers import LLMProvider
from edumind.retrieval.hybrid_retriever import HybridRetriever
from edumind.retrieval.models import RetrievalResult

from .contextualizer import ConversationContextualizer
from .prompts import tutor_prompt
from .state import TutorState


_REPLY_KEYS = ("answer", "reply", "response", "message", "text")


def plain_reply(raw: str) -> str:
    """Plain text from a small-talk reply.

    The Gemini provider always asks for JSON, so a casual reply can arrive as {"reply": "..."}.
    Unwrap it; text that is not JSON (or has no string field) is returned unchanged.
    """
    try:
        value = _json(raw)
    except (json.JSONDecodeError, TypeError, ValueError):
        return raw.strip() or raw
    if isinstance(value, str):
        return value.strip() or raw
    if isinstance(value, dict):
        for key in _REPLY_KEYS:
            if isinstance(value.get(key), str) and value[key].strip():
                return value[key].strip()
        strings = [item for item in value.values() if isinstance(item, str) and item.strip()]
        if len(strings) == 1:
            return strings[0].strip()
    return raw.strip() or raw


def _json(raw: str) -> dict[str, Any]:
    return loads_lenient(raw)


logger = logging.getLogger("edumind.tutor")


class TutorNodes:
    def __init__(
        self,
        contextualizer: ConversationContextualizer,
        retriever: HybridRetriever,
        llm: LLMProvider,
        top_k: int = 5,
    ) -> None:
        self.contextualizer = contextualizer
        self.retriever = retriever
        self.llm = llm
        self.top_k = top_k

    @staticmethod
    def _question(state: TutorState) -> str:
        return str(state["messages"][-1].content)

    def classify_intent(self, state: TutorState) -> TutorState:
        question = self._question(state)
        return {
            "current_question": question,
            "intent": self.contextualizer.classify(state["messages"], question),
            "adaptation": {},  # reset every turn: checkpoints would otherwise carry the last one over
        }

    def contextualize(self, state: TutorState) -> TutorState:
        question = state["current_question"]
        return {"standalone_question": self.contextualizer.rewrite(state["messages"], question)}

    def retrieve(self, state: TutorState) -> TutorState:
        results = self.retriever.retrieve(
            state["standalone_question"], state["course_id"], self.top_k
        )
        return {
            "retrieved_documents": [
                {"text": result.text, "metadata": result.metadata, "score": result.score}
                for result in results
            ]
        }

    def answer(self, state: TutorState) -> TutorState:
        documents = [
            RetrievalResult(
                text=item["text"],
                metadata=item["metadata"],
                score=float(item["score"]),
            )
            for item in state.get("retrieved_documents", [])
        ]
        math_mode = is_math_results(documents)
        context = build_math_context(documents) if math_mode else build_context(documents)
        prompt_builder = math_tutor_prompt if math_mode else tutor_prompt
        cited_pages: list[int] = []
        try:
            raw_reply = self.llm.generate(
                prompt_builder(
                    state["intent"], state["standalone_question"], context,
                    (state.get("adaptation") or {}).get("instructions"),
                )
            )
            payload = _json(raw_reply)
            answer = str(payload["answer"])
            # A reply with an answer but no flag is an answer: only an explicit true marks it insufficient.
            insufficient = payload.get("insufficient_context", False) is True
            if math_mode:
                cited_pages = [int(page) for page in payload.get("cited_pages") or []
                               if str(page).strip().isdigit()]
        except RuntimeError:
            # The model could not be reached or refused (quota, network, outage). That is not "the course
            # lacks material": let the API report it (HTTP 502 with the reason) so the student can retry.
            raise
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
            reason = f"{type(error).__name__}: {error}"[:200]
            preview = locals().get("raw_reply")
            logger.warning("Tutor answer failed (%s)%s", reason,
                           f"; model reply started with: {str(preview)[:200]!r}" if preview else "; no model reply")
            answer = f"I could not produce a reliable answer from the course context. ({reason})"
            insufficient = True
            math_mode = False
        if math_mode:
            answer += format_check_notes(
                check_math_answer(answer, cited_pages, documents, state.get("standalone_question", ""))
            )
        sources = [
            {
                "filename": document.source_filename,
                "page_number": document.page_number,
                "relevant_excerpt": document.text,
            }
            for document in documents
        ]
        return {
            "answer": answer,
            "sources": sources,
            "insufficient_context": insufficient or not documents,
            "messages": [AIMessage(content=answer)],
        }

    def explanation(self, state: TutorState) -> TutorState:
        return self.answer(state)

    def summarize(self, state: TutorState) -> TutorState:
        return self.answer(state)

    def compare(self, state: TutorState) -> TutorState:
        return self.answer(state)

    def clarify(self, state: TutorState) -> TutorState:
        return self.answer(state)

    def general(self, state: TutorState) -> TutorState:
        answer = plain_reply(self.llm.generate(
            f"Reply briefly and naturally to this student message: {state['current_question']}\n"
            'Return only JSON: {"answer": "string"}'
        ))
        return {"answer": answer, "sources": [], "insufficient_context": False, "messages": [AIMessage(content=answer)]}

    def learning_request(self, state: TutorState) -> TutorState:
        messages = {
            "GENERATE_QUIZ": "Quiz generation is available through POST /quizzes/generate.",
            "GET_PROGRESS": "Progress is available through the student progress API.",
            "GET_RECOMMENDATIONS": "Recommendations are available through the student recommendations API.",
            "EXPLAIN_WRONG_ANSWER": "Submit the quiz through POST /quizzes/{quiz_id}/submit to receive answer feedback.",
        }
        answer = messages.get(state["intent"], "Use the learning API for this request.")
        return {
            "answer": answer,
            "sources": [],
            "insufficient_context": False,
            "messages": [AIMessage(content=answer)],
        }
