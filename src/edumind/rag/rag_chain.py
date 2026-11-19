"""Orchestration for hybrid retrieval and grounded answer generation."""

import json
import re
from collections.abc import Callable

from .context_builder import build_context
from .prompts import question_prompt
from .providers import LLMProvider
from .schemas import RAGResponse, SourceCitation
from edumind.retrieval.hybrid_retriever import HybridRetriever
from edumind.retrieval.models import RetrievalResult


class RAGService:
    def __init__(
        self,
        retriever: HybridRetriever,
        llm: LLMProvider,
        reranker: Callable[[str, list[RetrievalResult]], list[RetrievalResult]] | None = None,
        top_k: int = 5,
        context_max_characters: int = 12000,
    ) -> None:
        self.retriever = retriever
        self.llm = llm
        self.reranker = reranker
        self.top_k = top_k
        self.context_max_characters = context_max_characters

    def ask(self, question: str, course_id: str) -> RAGResponse:
        if not question.strip():
            raise ValueError("question must not be empty")
        results = self.retriever.retrieve(question, course_id, self.top_k)
        if self.reranker:
            results = self.reranker(question, results)
        context = build_context(results, self.context_max_characters)
        raw = self.llm.generate(question_prompt(question, context))
        try:
            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE)
            payload = json.loads(cleaned)
            answer = RAGResponse(
                answer=str(payload["answer"]),
                insufficient_context=bool(payload["insufficient_context"]),
            )
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
            raise RuntimeError("LLM returned invalid RAG JSON") from error
        answer.sources = [
            SourceCitation(
                filename=result.source_filename,
                page_number=result.page_number,
                relevant_excerpt=result.text,
            )
            for result in results
        ]
        if not results:
            answer.insufficient_context = True
        return answer
