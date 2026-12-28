"""Specialized LangGraph tutor nodes."""

import json
import logging
import re
from typing import Any

from langchain_core.messages import AIMessage, RemoveMessage

from edumind.rag.context_builder import build_context
from edumind.guardrails import (
    ContextGuard, GuardrailConfig, InputGuard, OutputGuard, monitor, screen_plain, validate_citations,
)
from edumind.guardrails.output_guard import SAFE_LEAK_MESSAGE
from edumind.guardrails import math_guard
from edumind.guardrails.input_guard import is_french, sanitize
from edumind.math.tutoring import (
    MathChecks, build_math_context, format_check_notes, is_math_results, math_tutor_prompt,
)
from edumind.rag.jsonutil import loads_lenient
from edumind.rag.providers import LLMProvider
from edumind.retrieval.hybrid_retriever import HybridRetriever
from edumind.retrieval.models import RetrievalResult

from .contextualizer import ConversationContextualizer
from .hints import BIGGER_HINT, FULL_SOLUTION, SMALL_HINT, WITHHELD, gives_away_answer, hint_prompt, solution_note
from .prompts import general_prompt, tutor_prompt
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
        self.config = GuardrailConfig.from_environment()
        self.input_guard = InputGuard(self.config)
        self.context_guard = ContextGuard()
        self.output_guard = OutputGuard(self.config)

    @staticmethod
    def _question(state: TutorState) -> str:
        return sanitize(str(state["messages"][-1].content))

    # -- guardrail nodes -------------------------------------------------------------------------
    def guard_input(self, state: TutorState) -> TutorState:
        """First node: validate the message before any model sees it. A refused message is removed from the
        stored history so that it can never reach a later prompt as 'conversation history'."""
        decision = self.input_guard.check(state["messages"][-1].content, state.get("thread_id", ""))
        fresh = {"guardrail": {"status": "ok", "category": None, "notes": [], "retries": 0},
                 "retry_count": 0, "guard_feedback": "", "draft": {}, "hint": None}
        if state.get("help_level", 0) < BIGGER_HINT:  # a new question ends the previous exercise
            fresh.update(help_question="", help_hints=[])
        if decision.passed:
            return fresh
        return {
            **fresh,
            "guardrail": {"status": "rejected", "category": decision.category, "notes": decision.reasons[:1], "retries": 0},
            "answer": decision.message, "sources": [], "insufficient_context": False, "intent": "GENERAL",
            "messages": [RemoveMessage(id=state["messages"][-1].id)],
        }

    def guard_context(self, state: TutorState) -> TutorState:
        """After retrieval: drop passages with invalid provenance, no content or embedded instructions."""
        documents = state.get("retrieved_documents", [])
        report = self.context_guard.check(documents)
        guardrail = dict(state.get("guardrail") or {})
        guardrail["dropped_passages"] = len(report.issues)
        guardrail["unreliable_pages"] = report.unreliable_pages
        if report.action == "reject":
            guardrail.update(status="warning", category=report.category)
        elif report.action == "warn":
            guardrail.update(status="warning", category=report.category)
            guardrail["notes"] = list(guardrail.get("notes", [])) + report.reasons
        return {"retrieved_documents": [documents[i] for i in report.usable], "guardrail": guardrail}

    def no_context(self, state: TutorState) -> TutorState:
        """Retrieval gave nothing usable: say so without a model call (insufficient context vs invalid data)."""
        category = (state.get("guardrail") or {}).get("category") or "insufficient_context"
        french = is_french(state.get("current_question", ""))
        if category == "invalid_retrieval":
            answer = ("Les passages retrouvés n'ont pas pu être utilisés de façon fiable (source ou contenu invalide). "
                      "Réessayez, ou réimportez le cours." if french else
                      "The retrieved passages could not be used reliably (invalid source or content). "
                      "Please try again, or re-upload the course.")
        else:
            answer = ("Le cours sélectionné ne contient pas d'information qui répond à cette question, donc je ne vais "
                      "pas deviner. Reformulez la question ou vérifiez que le bon cours est sélectionné." if french else
                      "The selected course does not contain material that answers this question, so I won't guess. "
                      "Try rephrasing it, or check that the right course is selected.")
        guardrail = dict(state.get("guardrail") or {})
        guardrail.update(status="warning", category=category)
        return {"answer": answer, "sources": [], "insufficient_context": category == "insufficient_context",
                "guardrail": guardrail, "messages": [AIMessage(content=answer)]}

    def classify_intent(self, state: TutorState) -> TutorState:
        if state.get("help_level", 0) >= BIGGER_HINT:  # the message is only "bigger hint": keep the exercise
            return {"current_question": state["help_question"], "intent": "QUESTION", "adaptation": {}}
        question = self._question(state)
        return {
            "current_question": question,
            "intent": self.contextualizer.classify(state["messages"], question),
            "adaptation": {},  # reset every turn: checkpoints would otherwise carry the last one over
        }

    def contextualize(self, state: TutorState) -> TutorState:
        if state.get("help_level", 0) >= BIGGER_HINT:
            return {"standalone_question": state["help_question"]}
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

    # -- generation, validation, delivery (graph nodes; answer() chains them for direct callers) ------------
    @staticmethod
    def _documents(state: TutorState) -> list[RetrievalResult]:
        return [
            RetrievalResult(text=item["text"], metadata=item["metadata"], score=float(item["score"]))
            for item in state.get("retrieved_documents", [])
        ]

    def generate(self, state: TutorState) -> TutorState:
        """One model call. Provider failures (RuntimeError/LLMError) are not guardrail outcomes: they propagate."""
        documents = self._documents(state)
        math_mode = is_math_results(documents)
        context = build_math_context(documents) if math_mode else build_context(documents)
        instructions = (state.get("adaptation") or {}).get("instructions")
        level, hints = state.get("help_level", 0), state.get("help_hints") or []
        if level in (SMALL_HINT, BIGGER_HINT):
            prompt = hint_prompt(level, state["standalone_question"], context, hints, instructions)
        else:
            prompt_builder = math_tutor_prompt if math_mode else tutor_prompt
            prompt = prompt_builder(state["intent"], state["standalone_question"], context, instructions)
            if level == FULL_SOLUTION and hints:
                prompt += solution_note(hints)
        if state.get("guard_feedback"):
            prompt += "\nYour previous reply was rejected by a validator. " + state["guard_feedback"] + "\n"
        return {"draft": {"raw": self.llm.generate(prompt)}}

    def validate_output(self, state: TutorState) -> TutorState:
        """Structure, leakage, citations. Sets ``guard_retry`` when one bounded regeneration is worthwhile."""
        documents = self._documents(state)
        retries = int(state.get("retry_count", 0))
        can_retry = retries < self.config.max_retries
        draft = dict(state.get("draft") or {})
        report = self.output_guard.check(draft.get("raw", ""))
        guardrail = dict(state.get("guardrail") or {})
        if report.action == "retry" or report.action == "reject":
            draft.update(reply=None, reason=",".join(report.reasons) or "invalid_output", leak=report.redacted,
                         preview=str(draft.get("raw", ""))[:120])
            guardrail.update(status="failed", category="invalid_output")
            if report.action == "retry" and can_retry:
                monitor.record("output", "retry", "invalid_output", "generation", 0.0, retries=1)
                return {"draft": draft, "guardrail": guardrail, "retry_count": retries + 1, "guard_retry": True,
                        "guard_feedback": "Return valid JSON exactly in the requested shape with a non-empty answer."}
            return {"draft": draft, "guardrail": guardrail, "guard_retry": False}
        reply = report.reply
        draft["reply"] = reply.model_dump()
        draft["output_reasons"] = report.reasons
        if state.get("help_level", 0) in (SMALL_HINT, BIGGER_HINT) and gives_away_answer(
                draft.get("raw", ""), reply.answer, state.get("standalone_question", "")):
            if can_retry:
                return {"draft": draft, "retry_count": retries + 1, "guard_retry": True,
                        "guard_feedback": "The hint contained the final result. Rewrite it without the final result."}
            draft["withheld"] = True
            return {"draft": draft, "guard_retry": False}
        retrieved_pages = {doc.page_number for doc in documents}
        citations = validate_citations(reply.answer, reply.cited_pages, retrieved_pages, reply.insufficient_context)
        draft["citation"] = {"invalid": citations.invalid_pages, "missing": citations.missing}
        if citations.action == "retry" and can_retry:
            monitor.record("citation", "retry", "invalid_citation", "generation", 0.0, retries=1)
            return {"draft": draft, "retry_count": retries + 1, "guard_retry": True,
                    "guard_feedback": citations.feedback(sorted(retrieved_pages))}
        return {"draft": draft, "guard_retry": False}

    def deliver(self, state: TutorState) -> TutorState:
        documents = self._documents(state)
        draft = state.get("draft") or {}
        guardrail = dict(state.get("guardrail") or {})
        guardrail["retries"] = int(state.get("retry_count", 0))
        reply = draft.get("reply")
        level = state.get("help_level", 0)
        # After a failed "bigger hint" the student keeps the help they had, and can ask again.
        previous_hint = {"level": level - 1} if level >= BIGGER_HINT else None
        if draft.get("withheld"):
            answer = WITHHELD[1 if is_french(state.get("current_question", "")) else 0]
            return {"answer": answer, "sources": self._sources(documents), "insufficient_context": False,
                    "guardrail": guardrail, "hint": {"level": level}, "help_question": state["standalone_question"],
                    "messages": [AIMessage(content=answer)]}
        if reply is None:  # validation failed after the allowed retry: honest failure, never a guessed answer
            reason = str(draft.get("reason", "invalid_output"))[:200]
            if draft.get("leak"):
                answer = SAFE_LEAK_MESSAGE[1 if is_french(state.get("current_question", "")) else 0]
            else:
                answer = f"I could not produce a reliable answer from the course context. ({reason})"
                logger.warning("Tutor answer failed (%s)%s", reason,
                               f"; model reply started with: {draft['preview']!r}" if draft.get("preview") else "; no model reply")
            guardrail.update(status="failed", category="invalid_output")
            return {"answer": answer, "sources": self._sources(documents), "insufficient_context": False,
                    "guardrail": guardrail, "hint": previous_hint, "messages": [AIMessage(content=answer)]}
        answer, insufficient, cited = reply["answer"], reply["insufficient_context"], reply["cited_pages"]
        help_update: dict[str, Any] = {}
        if level and not insufficient:
            help_update = {"hint": {"level": level}, "help_question": state["standalone_question"],
                           "help_hints": [*(state.get("help_hints") or []), answer] if level < FULL_SOLUTION else []}
        notes = list(guardrail.get("notes", []))
        if is_math_results(documents):
            report = math_guard.check_answer(answer, cited, documents, state.get("standalone_question", ""),
                                             insufficient_context=insufficient,
                                             is_hint=level in (SMALL_HINT, BIGGER_HINT))
            answer += math_guard.notes(report)
            if report.action == "warn":
                guardrail.update(status="warning", category="unverified_math")
                notes += report.reasons
        else:
            invalid = (draft.get("citation") or {}).get("invalid", [])
            if invalid:
                answer += format_check_notes(MathChecks(unsupported_citations=sorted(invalid)))
        citation = draft.get("citation") or {}
        if citation.get("invalid"):
            guardrail.update(status="warning", category="invalid_citation")
            notes.append("invalid_citation")
        if citation.get("missing"):
            guardrail.setdefault("category", "invalid_citation")
            guardrail["status"] = "warning" if guardrail.get("status") != "failed" else "failed"
            guardrail["category"] = guardrail.get("category") or "invalid_citation"
            notes.append("missing_citation")
        if draft.get("output_reasons"):
            notes += draft["output_reasons"]
        guardrail["notes"] = list(dict.fromkeys(notes))
        return {
            "answer": answer, "sources": self._sources(documents),
            "insufficient_context": insufficient or not documents,
            "guardrail": guardrail, "messages": [AIMessage(content=answer)], **help_update,
        }

    @staticmethod
    def _sources(documents: list[RetrievalResult]) -> list[dict[str, Any]]:
        return [
            {"filename": d.source_filename, "page_number": d.page_number, "relevant_excerpt": d.text}
            for d in documents
        ]

    def answer(self, state: TutorState) -> TutorState:
        """generate -> validate (bounded retries) -> deliver, for callers that do not run the graph."""
        update: dict[str, Any] = dict(state)
        update.update(self.generate(update))
        update.update(self.validate_output(update))
        while update.get("guard_retry"):
            update.update(self.generate(update))
            update.update(self.validate_output(update))
        return self.deliver(update)  # type: ignore[arg-type]

    def explanation(self, state: TutorState) -> TutorState:
        return self.generate(state)

    def summarize(self, state: TutorState) -> TutorState:
        return self.generate(state)

    def compare(self, state: TutorState) -> TutorState:
        return self.generate(state)

    def clarify(self, state: TutorState) -> TutorState:
        return self.generate(state)

    def general(self, state: TutorState) -> TutorState:
        answer, flagged = screen_plain(plain_reply(self.llm.generate(general_prompt(state["messages"]))))
        guardrail = dict(state.get("guardrail") or {})
        if flagged:
            guardrail.update(status="warning", category="invalid_output", notes=["internal_leak"])
        return {"answer": answer, "sources": [], "insufficient_context": False, "guardrail": guardrail,
                "messages": [AIMessage(content=answer)]}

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
