"""FastAPI application entry point with lifespan (DB init + indexing)."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from sqlalchemy import text

from app.api import chat, health, sessions, users
from app.config import settings
from app.db.connection import AsyncSessionLocal, Base, engine
from app.retrieval.indexer import ensure_indexed

logging.basicConfig(level=logging.INFO, format="%(levelname)s  %(name)s  %(message)s")
logger = logging.getLogger(__name__)


async def _init_db() -> None:
    """Create pgvector extension and all tables on Render (idempotent)."""
    async with engine.begin() as conn:
        # pgvector extension — required before any vector column
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.execute(text('CREATE EXTENSION IF NOT EXISTS "pgcrypto"'))
        # Create all ORM-mapped tables if they don't exist
        await conn.run_sync(Base.metadata.create_all)
    logger.info("Database schema initialised.")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.ensure_dirs()
    logger.info("Starting Census Q&A API …")

    await _init_db()

    # Build vector index from census documents (skipped if already populated)
    async with AsyncSessionLocal() as db:
        await ensure_indexed(db)

    logger.info("Ready.")
    yield
    await engine.dispose()


app = FastAPI(title="Census Q&A API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount artifacts directory for static file serving
artifacts_path = settings.artifacts_dir
artifacts_path.mkdir(parents=True, exist_ok=True)
app.mount("/artifacts", StaticFiles(directory=str(artifacts_path)), name="artifacts")

app.include_router(health.router)
app.include_router(users.router)
app.include_router(chat.router)
app.include_router(sessions.router)
