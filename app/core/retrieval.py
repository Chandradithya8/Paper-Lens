"""Retrieve full chunks for search, chat and evaluation."""

import ssl

import httpx

from app.config import ENV_FILE, settings
from app.core import cache, tracing


def jina_request(url, payload):
    response = httpx.post(
        url,
        headers={"Authorization": f"Bearer {settings.JINA_API_KEY.get_secret_value()}"},
        json=payload,
        timeout=settings.HTTP_TIMEOUT_SECONDS,
    )
    return response.raise_for_status().json()


def embed_query(query, redis=None):
    name = cache.embedding_key(query)
    cached = cache.read(redis, name)
    if cached is not None:
        return cached

    data = jina_request(settings.JINA_EMBEDDINGS_URL, {
        "model": settings.JINA_EMBEDDING_MODEL,
        "task": "retrieval.query",
        "dimensions": settings.EMBEDDING_DIMS,
        "input": [query],
    })
    vector = data["data"][0]["embedding"]
    if len(vector) != settings.EMBEDDING_DIMS:
        raise ValueError("Query dimensions do not match the index")
    cache.write(redis, name, vector)
    return vector


def create_es_client():
    tls = ssl.create_default_context(cafile=str(ENV_FILE.parent / settings.ES_CA_CERT))
    return httpx.Client(
        base_url=settings.ES_URL,
        auth=(settings.ES_USERNAME, settings.ES_PASSWORD.get_secret_value()),
        verify=tls,
        timeout=httpx.Timeout(settings.HTTP_TIMEOUT_SECONDS, pool=settings.ES_POOL_TIMEOUT),
        limits=httpx.Limits(
            max_connections=settings.ES_POOL_MAX_SIZE,
            max_keepalive_connections=settings.ES_POOL_MAX_SIZE,
            keepalive_expiry=settings.ES_KEEPALIVE_SECONDS,
        ),
    )


def elastic_search(client, k, **clause):
    response = client.post(
        f"/{settings.ES_INDEX}/_search",
        extensions={"sni_hostname": settings.ES_TLS_NAME},
        json={
            "size": k,
            "_source": ["paper_id", "title", "url", "page", "text"],
            **clause,
        },
    )
    hits = response.raise_for_status().json()["hits"]["hits"]
    return [{"id": hit["_id"], "score": hit["_score"], **hit["_source"]} for hit in hits]


def lexical_search(client, query, k):
    return elastic_search(client, k, query={"match": {"text": query}})


def semantic_search(client, query, k, redis=None):
    return elastic_search(client, k, knn={
        "field": "embedding",
        "query_vector": embed_query(query, redis),
        "k": k,
        "num_candidates": max(k, settings.KNN_CANDIDATES),
    })


def reciprocal_rank_fusion(lexical, semantic, k):
    # BM25 and cosine scores use different scales. Combine their 1-based ranks.
    merged = {}
    for ranking in (lexical, semantic):
        for rank, chunk in enumerate(ranking, start=1):
            key = chunk["id"]
            if key not in merged:
                merged[key] = {**chunk, "score": 0.0}
            merged[key]["score"] += 1 / (settings.RRF_CONSTANT + rank)
    return sorted(merged.values(), key=lambda chunk: chunk["score"], reverse=True)[:k]


def hybrid_search(client, query, k, redis=None):
    # Retrieve beyond the requested top k so lower-ranked matches can move up.
    window = max(k, settings.RRF_WINDOW)
    lexical = lexical_search(client, query, window)
    semantic = semantic_search(client, query, window, redis)
    return reciprocal_rank_fusion(lexical, semantic, k)


def rerank(query, chunks, k):
    """Score full passages with Jina and preserve their source metadata."""
    if not chunks:
        return []
    data = jina_request(settings.JINA_RERANK_URL, {
        "model": settings.JINA_RERANK_MODEL,
        "query": query,
        "documents": [chunk["text"] for chunk in chunks],
        "top_n": min(k, len(chunks)),
    })
    return [
        {**chunks[result["index"]], "score": result["relevance_score"]}
        for result in data["results"][:k]
    ]


def search(client: httpx.Client, query, search_type, k, *, use_rerank=False,
           unique_papers=False, redis=None, trace=None):
    name = cache.retrieval_key(query, search_type, k, use_rerank, unique_papers)
    # Look beyond the first k passages when ranking or grouping by paper.
    limit = max(k, settings.RERANK_CANDIDATES) if use_rerank or unique_papers else k
    with tracing.step(trace, "retrieval") as span:
        cached = cache.read(redis, name)
        if cached is not None:
            if span is not None:
                span.update(metadata={"cache_hit": True}, output={"count": len(cached)})
            return cached
        if search_type == "lexical":
            chunks = lexical_search(client, query, limit)
        elif search_type == "semantic":
            chunks = semantic_search(client, query, limit, redis)
        else:
            chunks = hybrid_search(client, query, limit, redis)
        if span is not None:
            span.update(metadata={"cache_hit": False}, output={"count": len(chunks)})

    if use_rerank and chunks:
        with tracing.step(trace, "reranking") as span:
            chunks = rerank(query, chunks, limit if unique_papers else k)
            if span is not None:
                span.update(metadata={"model": settings.JINA_RERANK_MODEL}, output={"count": len(chunks)})
    if unique_papers:
        papers = {}
        for chunk in chunks:
            papers.setdefault(chunk["paper_id"], chunk)
            if len(papers) == k:
                break
        chunks = list(papers.values())

    cache.write(redis, name, chunks)
    return chunks


def make_snippet(text, query):
    text = " ".join(text.split())
    limit = settings.SEARCH_SNIPPET_CHARS
    if len(text) <= limit:
        return text

    # Center exact matches, even when they occur near the end of a chunk.
    phrase = " ".join(query.split())
    match = text.lower().find(phrase.lower())
    if match < 0:
        return text[:limit - 1].rstrip() + "…"
    start = max(0, match - max(0, limit - len(phrase)) // 2)
    start = min(start, len(text) - limit + 1)
    prefix = "…" if start else ""
    end = start + limit - len(prefix)
    if end >= len(text):
        return prefix + text[start:].lstrip()
    return prefix + text[start:end - 1].strip() + "…"
