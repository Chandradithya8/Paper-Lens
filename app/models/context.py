from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

IngestionStatus = Literal["processing", "succeeded", "failed"]


class ContextRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    url: str = Field(min_length=1)


class Paper(BaseModel):
    paper_id: str
    url: str
    title: str | None
    status: IngestionStatus


class PaperStatus(BaseModel):
    paper_id: str
    title: str | None
    status: IngestionStatus
    error: str | None
