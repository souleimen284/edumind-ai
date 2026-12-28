"""Compiled LangGraph tutor with SQLite-backed checkpoints."""

import sqlite3
from pathlib import Path
from typing import Any

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from edumind.rag.providers import LLMProvider
from edumind.retrieval.hybrid_retriever import HybridRetriever

from .contextualizer import ConversationContextualizer
from .hints import BIGGER_HINT
from .learning_nodes import LearningNodes
from .nodes import TutorNodes
from .routing import (
    route_after_context_guard, route_after_contextualization, route_after_input, route_after_intent,
    route_after_validation,
)
from .state import TutorState


class TutorGraph:
    def __init__(
        self,
        retriever: HybridRetriever,
        llm: LLMProvider,
        database_path: str | Path,
        top_k: int = 5,
        learning=None,
    ) -> None:
        self.retriever = retriever
        self.llm = llm
        self.connection = sqlite3.connect(str(database_path), check_same_thread=False)
        self.checkpointer = SqliteSaver(self.connection)
        self.checkpointer.setup()
        nodes = TutorNodes(ConversationContextualizer(llm), retriever, llm, top_k)
        self.learning_nodes = LearningNodes(learning)
        learning_nodes = self.learning_nodes
        workflow = StateGraph(TutorState)
        workflow.add_node("guard_input", nodes.guard_input)
        workflow.add_node("classify_intent", nodes.classify_intent)
        workflow.add_node("contextualize", nodes.contextualize)
        workflow.add_node("retrieve", nodes.retrieve)
        workflow.add_node("guard_context", nodes.guard_context)
        workflow.add_node("no_context", nodes.no_context)
        workflow.add_node("validate_output", nodes.validate_output)
        workflow.add_node("regenerate", nodes.generate)
        workflow.add_node("deliver", nodes.deliver)
        workflow.add_node("explanation", nodes.explanation)
        workflow.add_node("summarize", nodes.summarize)
        workflow.add_node("compare", nodes.compare)
        workflow.add_node("clarify", nodes.clarify)
        workflow.add_node("general", nodes.general)
        workflow.add_node("learning_request", nodes.learning_request)
        workflow.add_node("load_student_context", learning_nodes.load_student_context)
        workflow.add_node("personalize", learning_nodes.personalize)
        workflow.add_node("show_progress", learning_nodes.show_progress)
        workflow.add_node("recommend", learning_nodes.recommend)
        workflow.add_node("generate_quiz", learning_nodes.generate_quiz)
        workflow.add_node("explain_wrong_answer", learning_nodes.explain_wrong_answer)
        workflow.add_edge(START, "guard_input")
        workflow.add_conditional_edges(
            "guard_input", route_after_input, {"reject": END, "classify_intent": "classify_intent"}
        )
        workflow.add_edge("classify_intent", "load_student_context")
        workflow.add_conditional_edges("load_student_context", route_after_intent)
        workflow.add_edge("contextualize", "retrieve")
        workflow.add_edge("retrieve", "guard_context")
        workflow.add_conditional_edges(
            "guard_context", route_after_context_guard, {"personalize": "personalize", "no_context": "no_context"}
        )
        workflow.add_edge("no_context", END)
        workflow.add_conditional_edges("personalize", route_after_contextualization)
        for node_name in ("explanation", "summarize", "compare", "clarify", "regenerate"):
            workflow.add_edge(node_name, "validate_output")
        workflow.add_conditional_edges(
            "validate_output", route_after_validation, {"regenerate": "regenerate", "deliver": "deliver"}
        )
        workflow.add_edge("deliver", END)
        workflow.add_edge("general", END)
        workflow.add_edge("learning_request", END)
        for node_name in ("show_progress", "recommend", "generate_quiz", "explain_wrong_answer"):
            workflow.add_edge(node_name, END)
        self.graph = workflow.compile(checkpointer=self.checkpointer)

    @property
    def learning(self):
        return self.learning_nodes.service

    def attach_learning(self, service) -> None:
        """Give the tutor access to the learning service (profile, quizzes, recommendations)."""
        self.learning_nodes.service = service

    def invoke(
        self, message: str, course_id: str, thread_id: str, student_id: str | None = None,
        help_level: int = 0,
    ) -> dict[str, Any]:
        if not message.strip():
            raise ValueError("message must not be empty")
        if not course_id.strip() or not thread_id.strip():
            raise ValueError("course_id and thread_id must not be empty")
        config = {"configurable": {"thread_id": thread_id}}
        if help_level >= BIGGER_HINT and not self.graph.get_state(config).values.get("help_question"):
            raise ValueError("There is no exercise to continue in this conversation. Ask your question again in hint mode.")
        return self.graph.invoke(
            {
                "messages": [{"role": "user", "content": message}],
                "course_id": course_id,
                "student_id": (student_id or "").strip(),
                "thread_id": thread_id,
                "help_level": help_level,
            },
            config,
        )

    def history(self, thread_id: str) -> list[dict[str, str]]:
        snapshot = self.graph.get_state({"configurable": {"thread_id": thread_id}})
        return [
            {"role": message.type, "content": str(message.content)}
            for message in snapshot.values.get("messages", [])
        ]

    def close(self) -> None:
        self.connection.close()
