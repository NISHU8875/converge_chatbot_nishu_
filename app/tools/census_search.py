"""Tool: semantic search over indexed census documents."""
from __future__ import annotations

import logging

from langchain_core.tools import tool

from app.db.connection import AsyncSessionLocal
from app.db.repositories.memory_repo import search_document_chunks
from app.retrieval.embedder import embed_one
from app.schemas.tool_results import ChunkResult

logger = logging.getLogger(__name__)


@tool
async def census_search(query: str, top_k: int = 5) -> str:
    """Search the census documents for information relevant to the query.
    Returns relevant text passages with their source and section.
    Use this for any factual question about census data.

    Args:
        query: Natural language question or search phrase.
        top_k: Number of results to return (default 5).
    """
    try:
        embedding = embed_one(query)
        async with AsyncSessionLocal() as db:
            rows = await search_document_chunks(db, embedding, top_k=top_k)

        if not rows:
            return "No relevant census data found for this query."

        results = []
        for r in rows:
            chunk = ChunkResult(
                chunk_id=r["id"],
                source_file=r["source_file"],
                section=r["section"],
                chunk_text=r["chunk_text"],
                score=r["score"],
            )
            results.append(
                f"[SOURCE: {chunk.source_file} | SECTION: {chunk.section} | "
                f"CHUNK_ID: {chunk.chunk_id} | SCORE: {chunk.score:.3f}]\n"
                f"{chunk.chunk_text}\n"
            )

        return "\n---\n".join(results)

    except Exception as e:
        logger.error("census_search error: %s", e)
        return f"Search error: {e}"
