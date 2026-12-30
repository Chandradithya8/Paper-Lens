from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.config import settings


class ChatOptions(BaseModel):
    search_type: Literal["lexical", "semantic", "hybrid"] = "hybrid"
    k: int = Field(default=settings.CHAT_TOP_K, ge=1, le=10000)
    rerank: bool = True


class Message(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1)


class ChatRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    question: str = Field(min_length=1)
    history: list[Message] = Field(default_factory=list)


class Source(BaseModel):
    title: str
    url: str
    pages: list[int]


class ChatResponse(BaseModel):
    answer: str
    sources: list[Source]
