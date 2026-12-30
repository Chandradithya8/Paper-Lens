from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, HTTPException, Query, Request

from app.config import settings
from app.core import retrieval
from app.models.search import PaperResult, SearchRequest, SearchResult

router = APIRouter(tags=["Search"])


@router.post("/search")
def search(
    request: SearchRequest,
    http: Request,
    search_type: Literal["lexical", "semantic", "hybrid"],
    k: Annotated[int, Query(ge=1, le=10000)] = settings.SEARCH_DEFAULT_K,
    rerank: bool = False,
    unique_papers: Annotated[bool, Query(
        description="Return up to k distinct papers with their best matching snippet and no page number."
    )] = False,
) -> list[SearchResult] | list[PaperResult]:
    if (search_type != "lexical" or rerank) and not settings.JINA_API_KEY:
        raise HTTPException(503, "Semantic retrieval and reranking require JINA_API_KEY")

    try:
        chunks = retrieval.search(
            http.app.state.es_client, request.query, search_type, k,
            use_rerank=rerank, unique_papers=unique_papers,
        )
    except httpx.TimeoutException as exc:
        raise HTTPException(504, "Search service timed out") from exc
    except (httpx.HTTPError, OSError, ValueError) as exc:
        raise HTTPException(502, "Could not retrieve results from the search service") from exc

    result_type = PaperResult if unique_papers else SearchResult
    return [
        result_type(**chunk, snippet=retrieval.make_snippet(chunk["text"], request.query))
        for chunk in chunks
    ]
