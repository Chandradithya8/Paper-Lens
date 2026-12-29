import httpx
from fastapi import APIRouter, HTTPException

from app.core import context, db
from app.models.context import ContextRequest, Paper, PaperStatus

router = APIRouter(tags=["Context"])


@router.post("/context", status_code=202)
async def add_paper(request: ContextRequest) -> Paper:
    try:
        paper_id, url = context.parse_url(request.url)
    except ValueError as exc:
        raise HTTPException(422, "Expected an arXiv abstract or PDF URL") from exc

    paper, should_trigger = await db.claim_paper(paper_id, url)
    if should_trigger:
        try:
            await context.trigger_ingestion(paper_id, url)
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            error = f"Airflow trigger failed: {exc}"
            await db.fail_trigger(paper_id, error)
            raise HTTPException(502, "Could not start ingestion. Submit the paper again to retry.") from exc
    return Paper(**paper)


@router.get("/context")
def list_papers() -> list[Paper]:
    return db.list_papers()


@router.get("/context/{paper_id:path}/status", responses={404: {"description": "Paper not found"}})
def get_paper_status(paper_id: str) -> PaperStatus:
    """Look up an arXiv ID, including legacy IDs such as hep-th/9901001."""
    paper = db.get_paper_status(paper_id)
    if paper is None:
        raise HTTPException(404, "Paper not found")
    return PaperStatus(**paper)
