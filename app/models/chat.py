from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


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
    page: int


class ChatResponse(BaseModel):
    answer: str
    sources: list[Source]
