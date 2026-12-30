"""Map dependency failures to HTTP errors without exposing provider responses."""

import groq
import httpx
from fastapi import HTTPException

UPSTREAM_ERRORS = (httpx.HTTPError, groq.GroqError, OSError, ValueError, KeyError, IndexError)
INTERNAL_ERROR = "An unexpected error occurred. Please try again."


def upstream_error(exc, service):
    if isinstance(exc, groq.GroqError):
        service = "Groq"

    status = exc.response.status_code if isinstance(exc, (httpx.HTTPStatusError, groq.APIStatusError)) else None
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
