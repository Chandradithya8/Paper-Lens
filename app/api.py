from typing import Annotated, Literal

import httpx
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from app import retrieval
from app.config import settings

app = FastAPI(title="PaperLens")


class SearchRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    query: str = Field(min_length=1)


class SearchResult(BaseModel):
    paper_id: str
    title: str
    url: str
    page: int
    snippet: str
    score: float


def make_snippet(text, query):
    text = " ".join(text.split())
    limit = settings.SEARCH_SNIPPET_CHARS
    if len(text) <= limit:
        return text

    # Center exact matches, even when they occur near the end of a chunk.
    phrase = " ".join(query.split())
    match = text.lower().find(phrase.lower())
    if match < 0:
        return text[:limit - 1].rstrip() + "…"
    start = max(0, match - max(0, limit - len(phrase)) // 2)
    start = min(start, len(text) - limit + 1)
    prefix = "…" if start else ""
    end = start + limit - len(prefix)
    if end >= len(text):
        return prefix + text[start:].lstrip()
    return prefix + text[start:end - 1].strip() + "…"


@app.post("/search")
def search(
    request: SearchRequest,
    search_type: Literal["lexical", "semantic", "hybrid"],
    k: Annotated[int, Query(ge=1, le=10000)] = settings.SEARCH_DEFAULT_K,
    rerank: bool = False,
) -> list[SearchResult]:
    if (search_type != "lexical" or rerank) and not settings.JINA_API_KEY:
        raise HTTPException(503, "Semantic retrieval and reranking require JINA_API_KEY")

    try:
        chunks = retrieval.search(request.query, search_type, k, use_rerank=rerank)
    except httpx.TimeoutException as exc:
        raise HTTPException(504, "Search service timed out") from exc
    except (httpx.HTTPError, OSError, ValueError) as exc:
        raise HTTPException(502, "Could not retrieve results from the search service") from exc

    return [
        SearchResult(**chunk, snippet=make_snippet(chunk["text"], request.query))
        for chunk in chunks
    ]
