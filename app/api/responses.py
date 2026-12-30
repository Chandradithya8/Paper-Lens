"""OpenAPI descriptions for the responses returned by PaperLens."""

from pydantic import BaseModel


class ErrorResponse(BaseModel):
    detail: str


def error(description, example):
    return {
        "model": ErrorResponse,
        "description": description,
        "content": {"application/json": {"example": {"detail": example}}},
    }


def service_errors(service, validation_example):
    """Document failures common to ingestion, search and chat."""
    return {
        400: {
            **error("Invalid request or rate limit reached.", validation_example),
            "headers": {"Retry-After": {
                "description": "Retry delay or date, when supplied by a rate-limited service.",
                "schema": {"type": "string"},
            }},
        },
        500: error("Server or dependency failure.", f"{service} timed out. Please try again."),
    }


DATABASE_ERRORS = {
    500: error("Database or server failure.", "Paper database unavailable"),
}

STREAM_EXAMPLES = {
    "success": {
        "summary": "Answer with a citation",
        "value": 'data: {"type":"token","text":"The model uses attention."}\n\n'
                 'data: {"type":"sources","sources":[{"title":"Attention Is All You Need",'
                 '"url":"https://arxiv.org/abs/1706.03762","pages":[3]}]}\n\n',
    },
    "interrupted": {
        "summary": "Timeout after the first token",
        "value": 'data: {"type":"token","text":"The model"}\n\n'
                 'data: {"type":"error","status_code":500,"detail":"Chat service timed out. Please try again."}\n\n',
    },
}

STREAM_RESPONSE = {
    "description": "Token events followed by a sources event or a terminal error event.",
    "content": {"text/event-stream": {"schema": {"type": "string"}, "examples": STREAM_EXAMPLES}},
}
