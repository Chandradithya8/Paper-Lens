import httpx
from fastapi import APIRouter, HTTPException

from app.core import context, db
from app.models.context import ContextRequest, Paper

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
