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
    unique_papers: Annotated[bool, Query()] = False,
) -> list[SearchResult] | list[PaperResult]:
    """Search indexed papers and return up to `k` ranked matches.

    Send `query` in the request body. Set `search_type` to `lexical` for keyword
    matches, `semantic` for vector similarity or `hybrid` to combine both rankings
    with reciprocal rank fusion. Set `rerank=true` to rerank candidates with Jina.

    By default, each result includes a passage snippet, page number, score and
    paper details. With `unique_papers=true`, the API keeps the highest-ranked
    passage per paper after ranking and omits the page number. The candidate
    list may contain fewer than `k` distinct papers.
    """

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
