import json
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.api.responses import STREAM_RESPONSE, service_errors
from app.core import rag, tracing
from app.core.exceptions import INTERNAL_ERROR, UPSTREAM_ERRORS, log_failure, upstream_error
from app.models.chat import ChatOptions, ChatRequest, ChatResponse

router = APIRouter(tags=["Chat"], responses=service_errors("Chat service", "body.question: Field required"))


def chat_events(http: Request, request: ChatRequest, options: ChatOptions, run):
    """Yield chat events and translate retrieval and generation failures into HTTP errors."""

    history = [(message.role, message.content) for message in request.history]
    try:
        state = http.app.state
        with tracing.request_trace(state.langfuse, http.url.path, request.question, options.model_dump()) as trace:
            parts = []
            for event in run(
                state.es_client, request.question, history, redis=state.redis, trace=trace,
                search_type=options.search_type, k=options.k, rerank=options.rerank
            ):
                if event["type"] == "sources":
                    if trace is not None:
                        trace.update(output={"answer": "".join(parts), "sources": event["sources"]})
                    break
                parts.append(event["text"])
                yield event
            else:
                raise HTTPException(500, "Chat ended without a source list.")
        yield event
    except UPSTREAM_ERRORS as exc:
        raise upstream_error(exc, "Chat service") from exc

def full_response(events):
    parts = []
    for event in events:
        if event["type"] == "token":
            parts.append(event["text"])
        else:
            return ChatResponse(answer="".join(parts).strip(), sources=event["sources"])

def stream_response(http, events):
    # Resolve retrieval errors before sending the HTTP headers.
    first = next(events)

    def stream():
        try:
            yield f"data: {json.dumps(first)}\n\n"
            for event in events:
                yield f"data: {json.dumps(event)}\n\n"
            return
        except HTTPException as exc:
            code, detail = exc.status_code, exc.detail
            log_failure(http, exc, code, detail, streaming=True)
        except Exception as exc:
            code, detail = 500, INTERNAL_ERROR
            log_failure(http, exc, code, detail, streaming=True)
        error = {"type": "error", "status_code": code, "detail": detail}
        yield f"data: {json.dumps(error)}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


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

    return full_response(chat_events(http, request, options, rag.chat_events))


@router.post(
    "/chat/stream",
    response_class=StreamingResponse,
    responses={200: STREAM_RESPONSE},
)
def stream_chat(request: ChatRequest, options: Annotated[ChatOptions, Query()], http: Request):
    """Stream an answer as server-sent events using the same inputs as `POST /chat`.

    Each `data` field contains a JSON object. Append the `text` from each
    `token` event to build the answer. A successful stream ends with a
    `sources` event containing the cited papers and their page numbers.

    Invalid requests return HTTP 400. Failures before the first event return
    an HTTP error with a JSON `detail` message. Once the stream starts, the
    HTTP status stays 200. A failure ends the stream with an `error` event
    containing `status_code` and `detail`.
    """

    return stream_response(http, chat_events(http, request, options, rag.chat_events))

