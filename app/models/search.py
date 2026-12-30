from pydantic import BaseModel, ConfigDict, Field


class SearchRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    query: str = Field(min_length=1)


class PaperResult(BaseModel):
    paper_id: str
    title: str
    url: str
    snippet: str
    score: float


class SearchResult(PaperResult):
    page: int
