from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request

from app.api.responses import service_errors
from app.config import settings
from app.core import retrieval, tracing
from app.core.exceptions import UPSTREAM_ERRORS, upstream_error
from app.models.search import PaperResult, SearchRequest, SearchResult

router = APIRouter(tags=["Search"])


@router.post("/search", responses=service_errors("Search service", "query.search_type: Field required"))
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

    options = {"search_type": search_type, "k": k, "rerank": rerank, "unique_papers": unique_papers}
    with tracing.request_trace(http.app.state.langfuse, "/search", request.query, options) as trace:
        try:
            chunks = retrieval.search(
                http.app.state.es_client, request.query, search_type, k,
                use_rerank=rerank, unique_papers=unique_papers, redis=http.app.state.redis, trace=trace,
            )
        except UPSTREAM_ERRORS as exc:
            raise upstream_error(exc, "Search service") from exc

        result_type = PaperResult if unique_papers else SearchResult
        results = [
            result_type(**chunk, snippet=retrieval.make_snippet(chunk["text"], request.query))
            for chunk in chunks
        ]
        if trace is not None:
            trace.update(output={"count": len(results)})
        return results
