"""FastAPI application factory."""

import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from edumind.config import Settings
from edumind.graph.tutor_graph import TutorGraph
from edumind.rag.providers import create_llm_provider

from edumind.guardrails import monitor

from .courses import create_courses_router
from .pages import create_pages_router
from .suggestions import create_suggestions_router
from edumind.retrieval.bm25_retriever import BM25Retriever
from edumind.retrieval.dense_retriever import DenseRetriever
from edumind.retrieval.hybrid_retriever import HybridRetriever
from edumind.ingestion.embeddings import SentenceTransformerEmbeddings
from edumind.ingestion.vector_store import ChromaKnowledgeBase
from edumind.math.textutils import bm25_options

from .conversations import create_router
from .quizzes import create_quiz_router
from edumind.conversation.service import ConversationService
from edumind.learning.analytics import MasteryPolicy
from edumind.learning.db import create_session_factory
from edumind.learning.services import QuizService


def create_app(
    settings: Settings | None = None,
    tutor: TutorGraph | None = None,
    knowledge_base: ChromaKnowledgeBase | None = None,
) -> FastAPI:
    settings = settings or Settings.from_environment()
    if tutor is None:
        embeddings = SentenceTransformerEmbeddings(settings.embedding_model)
        store = ChromaKnowledgeBase(settings.chroma_persist_directory, embeddings)
        knowledge_base = store
        retriever = HybridRetriever(
            DenseRetriever(store),
            BM25Retriever(store, **bm25_options(settings)),
            settings.rrf_constant,
        )
        tutor = TutorGraph(
            retriever,
            create_llm_provider(settings.llm_provider, settings.llm_model),
            Path(settings.chroma_persist_directory) / "conversations.sqlite",
            settings.default_top_k,
        )
    app = FastAPI(title="EduMind AI Conversational Tutor")
    # Off by default. Browsers on another origin (a frontend not served through the Vite /api proxy)
    # are allowed only when EDUMIND_CORS_ORIGINS lists them, e.g. "http://localhost:5173".
    origins = [origin.strip() for origin in os.getenv("EDUMIND_CORS_ORIGINS", "").split(",") if origin.strip()]
    if origins:
        app.add_middleware(
            CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST", "DELETE"], allow_headers=["Content-Type"],
            expose_headers=["X-Page-Count"],
        )
    app.include_router(create_router(ConversationService(tutor)))
    if knowledge_base is not None:
        app.include_router(create_courses_router(knowledge_base, settings))
        app.include_router(create_pages_router(knowledge_base, settings))
        app.include_router(create_suggestions_router(knowledge_base, settings, tutor.llm))

    @app.get("/system/guardrails", tags=["system"])
    def guardrail_stats() -> dict:
        """Aggregated guardrail counters since the server started (metadata only, no message text)."""
        return monitor.snapshot()

    @app.get("/system/llm", tags=["system"])
    def active_llm() -> dict:
        """Active provider and model, for the Developer screen. Never includes credentials."""
        name = type(tutor.llm).__name__.removesuffix("Provider").lower() or settings.llm_provider
        return {"provider": name, "model": getattr(tutor.llm, "model", settings.llm_model)}

    if tutor is not None:
        retriever = tutor.retriever
        llm = tutor.llm
    else:
        embeddings = SentenceTransformerEmbeddings(settings.embedding_model)
        store = ChromaKnowledgeBase(settings.chroma_persist_directory, embeddings)
        retriever = HybridRetriever(
            DenseRetriever(store), BM25Retriever(store, **bm25_options(settings)), settings.rrf_constant
        )
        llm = create_llm_provider(settings.llm_provider, settings.llm_model)
    if settings is not None:
        learning_service = QuizService(
            create_session_factory(settings.quiz_database_path),
            retriever,
            llm,
            passing_threshold=settings.passing_threshold,
            mastery_policy=MasteryPolicy(
                decay=settings.mastery_decay,
                prior_questions=settings.mastery_prior_questions,
                min_questions=settings.mastery_min_questions,
                flag_min_questions=settings.flag_min_questions,
                trend_threshold=settings.trend_threshold,
                low_quiz_percentage=settings.low_quiz_percentage,
            ),
        )
        tutor.attach_learning(learning_service)
        app.include_router(create_quiz_router(learning_service, knowledge_base))
    return app
