"""Public API request and response models."""

from pydantic import BaseModel, Field


class ConversationCreateRequest(BaseModel):
    course_id: str = Field(min_length=1)


class ConversationCreateResponse(BaseModel):
    conversation_id: str
    course_id: str


class MessageRequest(BaseModel):
    course_id: str = Field(min_length=1)
    message: str = Field(min_length=1)


class TutorMessageResponse(BaseModel):
    conversation_id: str
    answer: str
    sources: list[dict]
    insufficient_context: bool


class HistoryResponse(BaseModel):
    conversation_id: str
    messages: list[dict[str, str]]
