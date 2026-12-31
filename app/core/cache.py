"""Best-effort Redis caching for exact matches in PaperLens."""

import hashlib
import json
import logging
from contextlib import nullcontext

from redis import Redis, RedisError
from redis.backoff import NoBackoff
from redis.retry import Retry

from app.config import settings

logger = logging.getLogger("uvicorn.error")


def create_client():
    """Connect lazily so Redis availability never blocks API startup."""
    if not settings.CACHE_ENABLED:
        return nullcontext(None)
    return Redis(
        host=settings.REDIS_HOST,
        port=settings.REDIS_PORT,
        password=settings.REDIS_PASSWORD.get_secret_value() if settings.REDIS_PASSWORD else None,
        socket_connect_timeout=settings.REDIS_TIMEOUT_SECONDS,
        socket_timeout=settings.REDIS_TIMEOUT_SECONDS,
        retry=Retry(NoBackoff(), 0),
    )


def key(kind, **inputs):
    # Keep questions and conversation text out of Redis key names.
    payload = json.dumps(inputs, sort_keys=True, separators=(",", ":")).encode()
    return f"paperlens:v1:{kind}:{hashlib.sha256(payload).hexdigest()}"


def embedding_key(query):
    return key(
        "embedding", query=query, model=settings.JINA_EMBEDDING_MODEL,
        url=settings.JINA_EMBEDDINGS_URL, dimensions=settings.EMBEDDING_DIMS
    )


def retrieval_key(query, search_type, k, rerank, unique_papers=False):
    return key(
        "retrieval", query=query, search_type=search_type, k=k, rerank=rerank,
        unique_papers=unique_papers, index=settings.ES_INDEX, host=settings.ES_URL,
        embedding=embedding_key(query), candidates=settings.KNN_CANDIDATES,
        rrf_window=settings.RRF_WINDOW, rrf_constant=settings.RRF_CONSTANT,
        reranker=settings.JINA_RERANK_MODEL, rerank_url=settings.JINA_RERANK_URL,
        rerank_candidates=settings.RERANK_CANDIDATES,
    )


def read(client, name):
    if client is None:
        return None
    try:
        value = client.get(name)
        return json.loads(value) if value is not None else None
    except (RedisError, OSError, ValueError) as exc:
        logger.warning("Skipping cache lookup (%s)", type(exc).__name__)
        return None


def write(client, name, value):
    if client is None:
        return
    try:
        client.set(name, json.dumps(value), ex=settings.CACHE_TTL_SECONDS)
    except (RedisError, OSError) as exc:
        logger.warning("Skipping cache write (%s)", type(exc).__name__)
