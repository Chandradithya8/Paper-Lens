import json
from typing import Annotated

import groq
import httpx
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.config import settings
from app.core import rag
from app.models.chat import ChatOptions, ChatRequest, ChatResponse

router = APIRouter(tags=["Chat"])


def chat_events(es_client: httpx.Client, request: ChatRequest, options: ChatOptions):
    if not settings.GROQ_API_KEY:
        raise HTTPException(503, "Chat requires GROQ_API_KEY")
    if (options.search_type != "lexical" or options.rerank) and not settings.JINA_API_KEY:
        raise HTTPException(503, "Semantic retrieval and reranking require JINA_API_KEY")
    history = [(message.role, message.content) for message in request.history]
    try:
        yield from rag.chat_events(
            es_client, request.question, history,
            search_type=options.search_type, k=options.k, rerank=options.rerank
        )
    except (httpx.TimeoutException, groq.APITimeoutError) as exc:
        raise HTTPException(504, "Chat service timed out") from exc
    except groq.APIStatusError as exc:
        detail = f"Groq rejected the chat request (HTTP {exc.status_code})."
        if exc.status_code == 404:
            detail += " Check GROQ_BASE_URL and GROQ_MODEL."
        raise HTTPException(502, detail) from exc
    except (httpx.HTTPError, groq.GroqError, OSError, ValueError, KeyError) as exc:
        raise HTTPException(502, "Could not retrieve or generate an answer") from exc


@router.post("/chat")
def chat(request: ChatRequest, options: Annotated[ChatOptions, Query()], http: Request) -> ChatResponse:
    parts = []
    for event in chat_events(http.app.state.es_client, request, options):
        if event["type"] == "token":
            parts.append(event["text"])
        else:
            return ChatResponse(answer="".join(parts).strip(), sources=event["sources"])
    raise HTTPException(502, "Chat ended without a source list")


@router.post("/chat/stream", response_class=StreamingResponse,
          responses={200: {"content": {"text/event-stream": {}}}})
def stream_chat(request: ChatRequest, options: Annotated[ChatOptions, Query()], http: Request):
    events = chat_events(http.app.state.es_client, request, options)
    # Resolve configuration and upstream errors before sending HTTP 200.
    first = next(events)

    def stream():
        yield f"data: {json.dumps(first)}\n\n"
        try:
            for event in events:
                yield f"data: {json.dumps(event)}\n\n"
        except HTTPException as exc:
            # Once streaming starts the HTTP status can no longer change.
            error = {"type": "error", "detail": exc.detail}
            yield f"data: {json.dumps(error)}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
