"""Validate arXiv links and submit ingestion runs through Airflow 3."""

import re
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

import httpx

from app.config import settings


def parse_url(url):
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or parsed.netloc.lower() not in {"arxiv.org", "www.arxiv.org"}:
        raise ValueError("Expected an arXiv link")

    # Modern IDs use YYMM.NNNN[N]. Older papers use archive/YYMMNNN.
    date = r"[0-9]{2}(?:0[1-9]|1[0-2])"
    modern = rf"{date}\.[0-9]{{4,5}}"
    legacy = rf"[a-zA-Z][a-zA-Z.-]*/{date}[0-9]{{3}}"
    version = r"(?:v[1-9][0-9]*)?"
    match = re.fullmatch(rf"/(abs|pdf)/((?:{modern}|{legacy}){version})(\.pdf)?", parsed.path)
    if not match or (match[1] == "abs" and match[3]):
        raise ValueError("Expected an arXiv abstract or PDF link")
    return match[2], f"https://arxiv.org/abs/{match[2]}"


@asynccontextmanager
async def airflow_client(timeout):
    """Authenticate and check that Airflow can accept ingestion runs."""
    async with httpx.AsyncClient(
        base_url=settings.AIRFLOW_URL, timeout=timeout
    ) as client:
        response = await client.post("/auth/token", json={
            "username": settings.AIRFLOW_USERNAME,
            "password": settings.AIRFLOW_PASSWORD.get_secret_value(),
        })
        token = response.raise_for_status().json()["access_token"]
        client.headers["Authorization"] = f"Bearer {token}"
        path = f"/api/v2/dags/{settings.AIRFLOW_DAG_ID}"
        dag = await client.get(path)
        if dag.raise_for_status().json()["is_paused"]:
            raise ValueError("Ingestion DAG is paused")
        yield client


async def trigger_ingestion(paper_id, url):
    async with airflow_client(settings.HTTP_TIMEOUT_SECONDS) as client:
        path = f"/api/v2/dags/{settings.AIRFLOW_DAG_ID}/dagRuns"
        response = await client.post(path, json={
            "logical_date": None,
            "conf": {"paper_id": paper_id, "url": url},
        })
        response.raise_for_status()
