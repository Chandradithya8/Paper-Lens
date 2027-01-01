"""Run with uvicorn app.main:app --reload from the project root."""

from contextlib import AsyncExitStack, asynccontextmanager

import psycopg
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api import agent, chat, context, search
from app.config import settings
from app.core import cache, db, retrieval, tracing
from app.core.startup import initialize
from app.core.exceptions import INTERNAL_ERROR, UPSTREAM_STATUS_ERRORS, log_failure


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with AsyncExitStack() as stack:
        es_client = stack.enter_context(
            retrieval.create_es_client()
        )

        await initialize(es_client)

        pool = await stack.enter_async_context(
            db.create_pool()
        )
        await pool.wait(timeout=settings.STARTUP_TIMEOUT_SECONDS)

        app.state.redis = stack.enter_context(cache.create_client())
        app.state.langfuse = tracing.create_client()
        if app.state.langfuse is not None:
            stack.callback(app.state.langfuse.flush)
        app.state.db_pool = pool
        app.state.es_client = es_client

        yield


app = FastAPI(title="PaperLens", lifespan=lifespan)
app.include_router(context.router)
app.include_router(search.router)
app.include_router(chat.router)
app.include_router(agent.router)


def api_schema():
    if app.openapi_schema:
        return app.openapi_schema
    # FastAPI automatically documents validation failures as 422, but we return 400.
    schema = FastAPI.openapi(app)
    for path in schema["paths"].values():
        for operation in path.values():
            operation["responses"].pop("422", None)
    for name in ("HTTPValidationError", "ValidationError"):
        schema["components"]["schemas"].pop(name, None)
    return schema


app.openapi = api_schema


@app.exception_handler(StarletteHTTPException)
async def http_error(request, exc):
    code = 400 if exc.status_code < 500 else 500
    if code == 500 or isinstance(exc.__cause__, UPSTREAM_STATUS_ERRORS):
        log_failure(request, exc, code, exc.detail)
    return JSONResponse(status_code=code, content={"detail": exc.detail}, headers=exc.headers)


@app.exception_handler(psycopg.OperationalError)
async def database_error(request, exc):
    log_failure(request, exc, 500, "Paper database unavailable")
    return JSONResponse(status_code=500, content={"detail": "Paper database unavailable"})


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    error = exc.errors()[0]
    field = ".".join(map(str, error["loc"]))
    return JSONResponse(status_code=400, content={"detail": f"{field}: {error['msg']}"})


@app.exception_handler(Exception)
async def internal_error(request, exc):
    log_failure(request, exc, 500, INTERNAL_ERROR)
    return JSONResponse(status_code=500, content={"detail": INTERNAL_ERROR})
