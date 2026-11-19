"""Specialized LangGraph tutor nodes."""

import json
import re
from typing import Any

from langchain_core.messages import AIMessage

from edumind.rag.context_builder import build_context
from edumind.rag.providers import LLMProvider
from edumind.retrieval.hybrid_retriever import HybridRetriever
from edumind.retrieval.models import RetrievalResult

from .contextualizer import ConversationContextualizer
from .prompts import tutor_prompt
from .state import TutorState


def _json(raw: str) -> dict[str, Any]:
    return json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE))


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
        context = build_context(documents)
        try:
            payload = _json(
                self.llm.generate(
                    tutor_prompt(
                        state["intent"], state["standalone_question"], context,
                        (state.get("adaptation") or {}).get("instructions"),
                    )
                )
            )
            answer = str(payload["answer"])
            insufficient = bool(payload["insufficient_context"])
        except (json.JSONDecodeError, KeyError, TypeError, ValueError, RuntimeError):
            answer = "I could not produce a reliable answer from the course context."
            insufficient = True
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
        answer = self.llm.generate(
            f"Reply briefly and naturally to this student message: {state['current_question']}"
        )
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
