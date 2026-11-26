"""Persistent ChromaDB knowledge base and dense retrieval."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any

import chromadb
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings


@dataclass(frozen=True)
class SearchResult:
    text: str
    page_number: int
    source_filename: str
    relevance_score: float
    metadata: dict[str, Any]


class ChromaKnowledgeBase:
    def __init__(self, persist_directory: str | Path, embeddings: Embeddings) -> None:
        self.persist_directory = Path(persist_directory)
        self.persist_directory.mkdir(parents=True, exist_ok=True)
        self.embeddings = embeddings
        self._client = chromadb.PersistentClient(path=str(self.persist_directory))

    @staticmethod
    def _collection_name(course_id: str) -> str:
        safe = "".join(character if character.isalnum() or character in "-_" else "_" for character in course_id)
        if not safe:
            raise ValueError("course_id must contain at least one alphanumeric character")
        return f"course_{safe[:50]}"

    @staticmethod
    def _document_fingerprint(documents: list[Document]) -> str:
        digest = sha256()
        for document in documents:
            digest.update(document.page_content.encode("utf-8"))
            digest.update(repr(sorted(document.metadata.items())).encode("utf-8"))
        return digest.hexdigest()

    def add_documents(self, documents: list[Document], course_id: str) -> int:
        if not documents:
            return 0
        if not course_id.strip():
            raise ValueError("course_id must not be empty")
        collection = self._client.get_or_create_collection(self._collection_name(course_id))
        fingerprint = self._document_fingerprint(documents)
        existing = collection.get(where={"document_fingerprint": fingerprint}, limit=1)
        if existing["ids"]:
            return 0

        texts = [document.page_content for document in documents]
        vectors = self.embeddings.embed_documents(texts)
        ids = [
            f"{course_id}:{fingerprint[:16]}:{index}"
            for index in range(len(documents))
        ]
        metadatas = []
        for document in documents:
            metadata = dict(document.metadata)
            metadata.update({"course_id": course_id, "document_fingerprint": fingerprint})
            metadatas.append(metadata)
        collection.add(ids=ids, documents=texts, embeddings=vectors, metadatas=metadatas)
        return len(documents)

    def has_course(self, course_id: str) -> bool:
        """True when the course already holds indexed chunks (read-only; never creates a collection)."""
        try:
            return self._client.get_collection(self._collection_name(course_id)).count() > 0
        except Exception:  # collection missing
            return False

    def list_courses(self) -> list[dict[str, Any]]:
        """Read-only overview of indexed courses: id, chunk count, source files and page count."""
        courses = []
        for entry in self._client.list_collections():
            collection = self._client.get_collection(getattr(entry, "name", entry))
            count = collection.count()
            if count == 0:
                continue
            metadatas = collection.get(include=["metadatas"]).get("metadatas") or []
            course_id = next((m.get("course_id") for m in metadatas if m and m.get("course_id")), None)
            if not course_id:
                continue
            files = sorted({m["source_filename"] for m in metadatas if m and m.get("source_filename")})
            pages = {(m.get("source_filename"), m.get("page_number")) for m in metadatas if m and m.get("page_number")}
            courses.append({"course_id": course_id, "chunks": count, "files": files, "pages": len(pages)})
        return sorted(courses, key=lambda course: course["course_id"].lower())

    def delete_course(self, course_id: str) -> None:
        try:
            self._client.delete_collection(self._collection_name(course_id))
        except ValueError:
            return

    def get_documents(self, course_id: str) -> list[Document]:
        """Return all indexed chunks for rebuilding sparse indexes."""
        collection = self._client.get_or_create_collection(self._collection_name(course_id))
        stored = collection.get(include=["documents", "metadatas"])
        documents = stored.get("documents") or []
        metadatas = stored.get("metadatas") or []
        return [
            Document(page_content=text, metadata=metadata or {})
            for text, metadata in zip(documents, metadatas)
        ]

    def search(self, question: str, course_id: str, top_k: int = 5) -> list[SearchResult]:
        if not question.strip():
            raise ValueError("question must not be empty")
        if top_k <= 0:
            raise ValueError("top_k must be positive")
        collection = self._client.get_or_create_collection(self._collection_name(course_id))
        if collection.count() == 0:
            return []
        result = collection.query(
            query_embeddings=[self.embeddings.embed_query(question)],
            n_results=top_k,
            include=["documents", "metadatas", "distances"],
        )
        documents = result.get("documents", [[]])[0]
        metadatas = result.get("metadatas", [[]])[0]
        distances = result.get("distances", [[]])[0]
        return [
            SearchResult(
                text=text,
                page_number=int(metadata.get("page_number", 0)),
                source_filename=str(metadata.get("source_filename", "")),
                relevance_score=1.0 - float(distance),
                metadata=metadata,
            )
            for text, metadata, distance in zip(documents, metadatas, distances)
        ]
