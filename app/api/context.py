from fastapi import APIRouter, HTTPException, Request

from app.api.responses import DATABASE_ERRORS, error, service_errors
from app.core import context, db, tracing
from app.core.exceptions import UPSTREAM_ERRORS, upstream_error
from app.models.context import ContextRequest, Paper, PaperStatus

router = APIRouter(tags=["Context"], responses=DATABASE_ERRORS)


@router.post(
    "/context",
    status_code=202,
    response_description="Ingestion requested or paper already submitted.",
    responses=service_errors("Airflow", "Expected an arXiv abstract or PDF URL"),
)
async def add_paper(request: ContextRequest, http: Request) -> Paper:
    """Submit an arXiv abstract or PDF URL and return the current ingestion status.

    New papers and previously failed papers start an Airflow ingestion run.
    Submitting a paper that is processing or already indexed returns its existing
    record. A 202 response does not guarantee that indexing has finished.

    An invalid URL returns 400. If Airflow cannot start the run, the API marks
    the paper as failed and reports the ingestion error. Resubmit the same URL to retry.
    """

    state = http.app.state
    with tracing.request_trace(state.langfuse, "POST /context") as trace:
        try:
            paper_id, url = context.parse_url(request.url)
        except ValueError as exc:
            raise HTTPException(400, "Expected an arXiv abstract or PDF URL") from exc

        if trace is not None:
            trace.update(input={"paper_id": paper_id})
        with tracing.step(trace, "db.claim_paper"):
            paper, should_trigger = await db.claim_paper(state.db_pool, paper_id, url)
        if should_trigger:
            try:
                with tracing.step(trace, "airflow.trigger_ingestion"):
                    await context.trigger_ingestion(paper_id, url)
            except UPSTREAM_ERRORS as exc:
                error = upstream_error(exc, "Airflow")
                with tracing.step(trace, "db.fail_trigger"):
                    await db.fail_trigger(state.db_pool, paper_id, error.detail)
                raise error from exc
        result = Paper(**paper)
        if trace is not None:
            trace.update(output={"status": result.status, "triggered": should_trigger})
        return result


@router.get("/context")
async def list_papers(http: Request) -> list[Paper]:
    """List all submitted papers, newest first.

    Each record includes the arXiv ID, abstract URL, title and ingestion status.
    The title can be null until ingestion retrieves it.
    """

    with tracing.request_trace(http.app.state.langfuse, "GET /context") as trace:
        with tracing.step(trace, "db.list_papers"):
            papers = await db.list_papers(http.app.state.db_pool)
        if trace is not None:
            trace.update(output={"count": len(papers)})
        return papers


@router.get(
    "/context/{paper_id:path}/status",
    responses={400: error("Invalid or unknown arXiv ID.", "Paper not found")},
)
async def get_paper_status(paper_id: str, http: Request) -> PaperStatus:
    """Return a paper's ingestion status and any recorded error.

    Use the arXiv ID returned by `POST /context`, including any version suffix.
    Legacy IDs such as `hep-th/9901001` are supported. The status is
    `processing`, `succeeded` or `failed`. An unknown ID returns 400.
    """

    with tracing.request_trace(http.app.state.langfuse, "GET /context/{paper_id}/status", paper_id) as trace:
        with tracing.step(trace, "db.get_paper_status"):
            paper = await db.get_paper_status(http.app.state.db_pool, paper_id)
        if paper is None:
            raise HTTPException(400, "Paper not found")
        result = PaperStatus(**paper)
        if trace is not None:
            trace.update(output={"status": result.status})
        return result
