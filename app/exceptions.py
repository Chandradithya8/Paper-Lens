"""Map dependency failures to HTTP errors without exposing provider responses."""

import logging
import traceback

import groq
import httpx
from fastapi import HTTPException, Request

logger = logging.getLogger("uvicorn.error")

UPSTREAM_STATUS_ERRORS = (httpx.HTTPStatusError, groq.APIStatusError)
UPSTREAM_ERRORS = (httpx.HTTPError, groq.GroqError, OSError, ValueError, KeyError, IndexError)
INTERNAL_ERROR = "An unexpected error occurred. Please try again."


def log_failure(request: Request, exc: Exception, status: int, detail: str, *, streaming=False):
    """Log the original stack without provider bodies, request data or credentials."""
    cause = exc.__cause__ if isinstance(exc, HTTPException) and exc.__cause__ else exc
    route = request.scope.get("route")
    upstream = ""
    if isinstance(cause, UPSTREAM_STATUS_ERRORS):
        upstream = f" upstream_status={cause.response.status_code}"
    if isinstance(cause, (httpx.HTTPError, groq.APIError)):
        try:
            upstream += f" upstream={cause.request.url.host}"
        except RuntimeError:
            pass  # HTTPX errors can be raised without an attached request.

    # Raw exception messages can contain API responses or the user's prompt.
    logger.log(
        logging.ERROR if status >= 500 else logging.WARNING,
        "%s %s %s=%s%s - %s\nTraceback (most recent call last):\n%s%s",
        request.method, getattr(route, "path", "<unknown>"),
        "stream_error" if streaming else "status", status, upstream, detail,
        "".join(traceback.format_tb(cause.__traceback__)), type(cause).__name__,
    )


def upstream_error(exc, service):
    if isinstance(exc, groq.GroqError):
        service = "Groq"

    status = exc.response.status_code if isinstance(exc, UPSTREAM_STATUS_ERRORS) else None
    if status == 429:
        retry = exc.response.headers.get("Retry-After")
        headers = {"Retry-After": retry} if retry else None
        return HTTPException(400, f"{service} rate limit reached. Please try again later.", headers=headers)
    if isinstance(exc, httpx.PoolTimeout):
        return HTTPException(500, f"{service} is busy. Please try again.")
    if status in (408, 504) or isinstance(exc, (httpx.TimeoutException, groq.APITimeoutError, TimeoutError)):
        return HTTPException(500, f"{service} timed out. Please try again.")
    if status == 503 or isinstance(exc, (httpx.ConnectError, groq.APIConnectionError, ConnectionError)):
        return HTTPException(500, f"{service} is unavailable. Please try again.")
    if status == 404 and isinstance(exc, groq.APIStatusError):
        return HTTPException(500, "Groq model or endpoint not found. Check GROQ_BASE_URL and GROQ_MODEL.")
    return HTTPException(500, f"{service} could not complete the request.")
