"""Agentic chat routes using the same response format as basic chat."""

from typing import Annotated

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse

from app.api.chat import chat_events, full_response, stream_response
from app.api.responses import STREAM_RESPONSE, service_errors
from app.core.graph import agent_events
from app.models.chat import ChatOptions, ChatRequest, ChatResponse

router = APIRouter(
    prefix="/chat/agent", tags=["Agentic chat"],
    responses=service_errors("Chat service", "body.question: Field required"),
)


@router.post("")
def agent_chat(request: ChatRequest, options: Annotated[ChatOptions, Query()], http: Request) -> ChatResponse:
    """Answer using graded evidence and up to two retrieval retries.

    Recent history helps resolve follow-up questions. Each attempt uses the
    selected search type, k and reranking settings. Insufficient evidence
    returns an explanation with an empty source list.
    """
    return full_response(chat_events(http, request, options, agent_events))


@router.post("/stream", response_class=StreamingResponse, responses={200: STREAM_RESPONSE})
def stream_agent_chat(request: ChatRequest, options: Annotated[ChatOptions, Query()], http: Request):
    """Stream only the final answer tokens and sources from agentic chat.

    Rewrites, retrieval and grading stay internal. Failures before the first
    token return HTTP 400 or 500. Later failures end the stream with an error event.
    """
    return stream_response(http, chat_events(http, request, options, agent_events))
