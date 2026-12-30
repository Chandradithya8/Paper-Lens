import json
from typing import Annotated

import groq
import httpx
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.core import rag
from app.models.chat import ChatOptions, ChatRequest, ChatResponse

router = APIRouter(tags=["Chat"])


def chat_events(es_client: httpx.Client, request: ChatRequest, options: ChatOptions):
    """Yield chat events and translate retrieval and generation failures into HTTP errors."""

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
    """Return a complete answer grounded in the indexed papers.

    Send a `question` and optional `history` of user and assistant messages.
    Use `search_type`, `k` and `rerank` to control how the API selects passages.
    Only recent history is used to interpret the question.

    Each cited paper appears once in `sources` with its title, URL and sorted,
    unique page numbers. If the passages do not support an answer, the API
    returns an explanation and an empty source list.
    """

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
    """Stream an answer as server-sent events using the same inputs as `POST /chat`.

    Each `data` field contains a JSON object. Append the `text` from each
    `token` event to build the answer. A successful stream ends with a
    `sources` event containing the cited papers and their page numbers.

    Invalid requests return HTTP 422. For valid requests, the server sends
    HTTP 200 before retrieval begins. Handled retrieval or generation failures
    end the stream with an `error` event containing `detail`, even if no
    `token` event has been sent. Check for this event when consuming the stream.
    """

    def stream():
        try:
            for event in chat_events(http.app.state.es_client, request, options):
                yield f"data: {json.dumps(event)}\n\n" # the first success yield makes sure that the retrieval and generation succeeded
        except HTTPException as exc:
            # Once streaming starts the HTTP status can no longer change.
            error = {"type": "error", "detail": exc.detail}
            yield f"data: {json.dumps(error)}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
