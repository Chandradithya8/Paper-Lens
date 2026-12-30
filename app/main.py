"""Run with uvicorn app.main:app --reload from the project root."""

from contextlib import AsyncExitStack, asynccontextmanager

import psycopg
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app.api import chat, context, search
from app.config import settings
from app.core import db, retrieval
from app.core.startup import initialize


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

        app.state.db_pool = pool
        app.state.es_client = es_client

        yield


app = FastAPI(title="PaperLens", lifespan=lifespan)
app.include_router(context.router)
app.include_router(search.router)
app.include_router(chat.router)


@app.exception_handler(psycopg.Error)
async def database_error(request, exc):
    return JSONResponse(status_code=503, content={"detail": "Paper database unavailable"})
