"""Compiled LangGraph tutor with SQLite-backed checkpoints."""

import sqlite3
from pathlib import Path
from typing import Any

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from edumind.rag.providers import LLMProvider
from edumind.retrieval.hybrid_retriever import HybridRetriever

from .contextualizer import ConversationContextualizer
from .nodes import TutorNodes
from .routing import route_after_contextualization, route_after_intent
from .state import TutorState


class TutorGraph:
    def __init__(
        self,
        retriever: HybridRetriever,
        llm: LLMProvider,
        database_path: str | Path,
        top_k: int = 5,
    ) -> None:
        self.retriever = retriever
        self.llm = llm
        self.connection = sqlite3.connect(str(database_path), check_same_thread=False)
        self.checkpointer = SqliteSaver(self.connection)
        self.checkpointer.setup()
        nodes = TutorNodes(ConversationContextualizer(llm), retriever, llm, top_k)
        workflow = StateGraph(TutorState)
        workflow.add_node("classify_intent", nodes.classify_intent)
        workflow.add_node("contextualize", nodes.contextualize)
        workflow.add_node("retrieve", nodes.retrieve)
        workflow.add_node("explanation", nodes.explanation)
        workflow.add_node("summarize", nodes.summarize)
        workflow.add_node("compare", nodes.compare)
        workflow.add_node("clarify", nodes.clarify)
        workflow.add_node("general", nodes.general)
        workflow.add_node("learning_request", nodes.learning_request)
        workflow.add_edge(START, "classify_intent")
        workflow.add_conditional_edges("classify_intent", route_after_intent)
        workflow.add_edge("contextualize", "retrieve")
        workflow.add_conditional_edges("retrieve", route_after_contextualization)
        for node_name in ("explanation", "summarize", "compare", "clarify"):
            workflow.add_edge(node_name, END)
        workflow.add_edge("general", END)
        workflow.add_edge("learning_request", END)
        self.graph = workflow.compile(checkpointer=self.checkpointer)

    def invoke(self, message: str, course_id: str, thread_id: str) -> dict[str, Any]:
        if not message.strip():
            raise ValueError("message must not be empty")
        if not course_id.strip() or not thread_id.strip():
            raise ValueError("course_id and thread_id must not be empty")
        return self.graph.invoke(
            {"messages": [{"role": "user", "content": message}], "course_id": course_id},
            {"configurable": {"thread_id": thread_id}},
        )

    def history(self, thread_id: str) -> list[dict[str, str]]:
        snapshot = self.graph.get_state({"configurable": {"thread_id": thread_id}})
        return [
            {"role": message.type, "content": str(message.content)}
            for message in snapshot.values.get("messages", [])
        ]

    def close(self) -> None:
        self.connection.close()
