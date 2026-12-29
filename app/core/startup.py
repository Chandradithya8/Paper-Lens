"""Prepare the application resources before FastAPI accepts requests."""

import asyncio
import logging
import ssl

import httpx

from app.config import ENV_FILE, settings
from app.core import db
from app.core.context import airflow_client

logger = logging.getLogger("uvicorn.error")


async def verify_airflow():
    async with airflow_client(settings.STARTUP_TIMEOUT_SECONDS) as client:
        response = await client.get("/api/v2/monitor/health")
        health = response.raise_for_status().json()
        for component in ("metadatabase", "scheduler", "dag_processor"):
            if health[component]["status"] != "healthy":
                raise RuntimeError(f"Airflow {component} is unhealthy")


def setup_index():
    fields = {
        "paper_id": {"type": "keyword"},
        "title": {"type": "text"},
        "url": {"type": "keyword"},
        "page": {"type": "integer"},
        "text": {"type": "text"},
        "embedding": {
            "type": "dense_vector",
            "dims": settings.EMBEDDING_DIMS,
            "index": True,
            "similarity": "cosine",
        },
    }
    index = settings.ES_INDEX
    auth = (settings.ES_USERNAME, settings.ES_PASSWORD.get_secret_value())
    tls = ssl.create_default_context(cafile=str(ENV_FILE.parent / settings.ES_CA_CERT))
    # The local port forward serves a certificate for the Kubernetes service.
    with httpx.Client(
        base_url=settings.ES_URL, auth=auth, verify=tls, timeout=settings.STARTUP_TIMEOUT_SECONDS
    ) as client:
        def request(method, path, **kwargs):
            return client.request(method, path, extensions={"sni_hostname": settings.ES_TLS_NAME}, **kwargs)

        exists = request("HEAD", f"/{index}")
        if exists.status_code == 404:
            created = request("PUT", f"/{index}", json={"mappings": {"properties": fields}})
            # A second worker may have created the index after our HEAD request.
            if created.status_code != 400 or created.json()["error"]["type"] != "resource_already_exists_exception":
                created.raise_for_status()
        else:
            exists.raise_for_status()

        mapping = request("GET", f"/{index}/_mapping").raise_for_status().json()
        actual = mapping[index]["mappings"].get("properties", {})
        for field, expected in fields.items():
            if not expected.items() <= actual.get(field, {}).items():
                raise ValueError(f"Incompatible mapping for {index}.{field}")

        response = request("GET", f"/_cluster/health/{index}")
        status = response.raise_for_status().json()["status"]
        if status == "yellow":
            logger.warning("Elasticsearch %s has unassigned replicas. Primary shards are available.", index)
        elif status != "green":
            raise RuntimeError(f"Index {index} health is {status}")


async def check_models(provider, url, models, api_key):
    """Check model availability without submitting a billable inference request."""
    if not api_key:
        logger.warning("%s API key missing. Features that need %s are unavailable.", provider, provider)
        return

    # Jina publishes its model list without authentication. Groq requires a key.
    headers = {}
    if provider == "Groq":
        headers["Authorization"] = f"Bearer {api_key.get_secret_value()}"
    try:
        async with httpx.AsyncClient(timeout=settings.STARTUP_TIMEOUT_SECONDS) as client:
            response = await client.get(url, headers=headers)
            available = {model["id"].removeprefix("jina-ai/") for model in response.raise_for_status().json()["data"]}
            missing = models - available
            if missing:
                logger.warning("%s models not listed: %s", provider, ", ".join(sorted(missing)))
            else:
                logger.info("%s models available", provider)
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
        logger.warning("Could not verify %s models: %s", provider, exc)


async def initialize():
    checks = (
        ("PostgreSQL", lambda: asyncio.to_thread(db.setup_database)),
        ("Elasticsearch", lambda: asyncio.to_thread(setup_index)),
        ("Airflow", verify_airflow),
    )
    for service, check in checks:
        try:
            await check()
        except Exception as exc:
            raise RuntimeError(f"{service} startup check failed: {exc}") from exc
        logger.info("%s ready", service)

    await asyncio.gather(
        check_models(
            "Jina", settings.JINA_EMBEDDINGS_URL.rsplit("/", 1)[0] + "/models",
            {settings.JINA_EMBEDDING_MODEL, settings.JINA_RERANK_MODEL}, settings.JINA_API_KEY,
        ),
        check_models(
            "Groq", settings.GROQ_BASE_URL.rstrip("/") + "/models",
            {settings.GROQ_MODEL}, settings.GROQ_API_KEY,
        ),
    )
