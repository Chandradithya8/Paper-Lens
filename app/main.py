"""Run with uvicorn app.main:app --reload from the project root."""

from contextlib import asynccontextmanager

import psycopg
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app.api import chat, context, search
from app.core.startup import initialize


@asynccontextmanager
async def lifespan(app: FastAPI):
    await initialize()
    yield


app = FastAPI(title="PaperLens", lifespan=lifespan)
app.include_router(context.router)
app.include_router(search.router)
app.include_router(chat.router)


@app.exception_handler(psycopg.Error)
async def database_error(request, exc):
    return JSONResponse(status_code=503, content={"detail": "Paper database unavailable"})
