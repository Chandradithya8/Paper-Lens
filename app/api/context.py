import httpx
from fastapi import APIRouter, HTTPException, Request

from app.core import context, db
from app.models.context import ContextRequest, Paper, PaperStatus

router = APIRouter(tags=["Context"])


@router.post("/context", status_code=202)
async def add_paper(request: ContextRequest, http: Request) -> Paper:
    try:
        paper_id, url = context.parse_url(request.url)
    except ValueError as exc:
        raise HTTPException(422, "Expected an arXiv abstract or PDF URL") from exc

    paper, should_trigger = await db.claim_paper(http.app.state.db_pool, paper_id, url)
    if should_trigger:
        try:
            await context.trigger_ingestion(paper_id, url)
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            error = f"Airflow trigger failed: {exc}"
            await db.fail_trigger(http.app.state.db_pool, paper_id, error)
            raise HTTPException(502, "Could not start ingestion. Submit the paper again to retry.") from exc
    return Paper(**paper)


@router.get("/context")
async def list_papers(http: Request) -> list[Paper]:
    return await db.list_papers(http.app.state.db_pool)


@router.get("/context/{paper_id:path}/status", responses={404: {"description": "Paper not found"}})
async def get_paper_status(paper_id: str, http: Request) -> PaperStatus:
    """Look up an arXiv ID, including legacy IDs such as hep-th/9901001."""
    paper = await db.get_paper_status(http.app.state.db_pool, paper_id)
    if paper is None:
        raise HTTPException(404, "Paper not found")
    return PaperStatus(**paper)
