"""Langfuse Cloud tracing for PaperLens API requests."""

import logging
from contextlib import contextmanager, nullcontext

from langfuse import Langfuse
from langfuse.langchain import CallbackHandler

from app.config import settings


def create_client():
    if not (settings.LANGFUSE_PUBLIC_KEY and settings.LANGFUSE_SECRET_KEY):
        logging.getLogger("uvicorn.error").info("Langfuse tracing disabled until both keys are set")
        return None
    return Langfuse(
        base_url=settings.LANGFUSE_BASE_URL,
        public_key=settings.LANGFUSE_PUBLIC_KEY.get_secret_value(),
        secret_key=settings.LANGFUSE_SECRET_KEY.get_secret_value(),
    )


@contextmanager
def request_trace(client, endpoint, payload=None, options=None):
    if client is None:
        yield None
        return

    # FastAPI can resume a stream on another thread. Pass the parent explicitly.
    trace = client.start_observation(name=endpoint, input=payload, metadata=options)
    try:
        yield trace
    except Exception as exc:
        trace.update(level="ERROR", status_message=type(exc).__name__)
        raise
    finally:
        trace.end()


def step(trace, name):
    if trace is None:
        return nullcontext()
    return trace.start_as_current_observation(
        name=name, as_type="retriever" if name == "retrieval" else "span"
    )


def chain_config(trace):
    if trace is None:
        return None
    handler = CallbackHandler(
        public_key=settings.LANGFUSE_PUBLIC_KEY.get_secret_value(),
        trace_context={"trace_id": trace.trace_id, "parent_span_id": trace.id},
    )
    return {"callbacks": [handler], "run_name": "generate-answer"}
