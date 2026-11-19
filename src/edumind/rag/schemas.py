"""Structured RAG response models."""

from pydantic import BaseModel, Field


class SourceCitation(BaseModel):
    filename: str
    page_number: int
    relevant_excerpt: str


class RAGResponse(BaseModel):
    answer: str
    sources: list[SourceCitation] = Field(default_factory=list)
    insufficient_context: bool = False
