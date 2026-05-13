import uuid
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import LongTermMemory


async def save_long_term_fact(
    db: AsyncSession,
    user_id: uuid.UUID,
    fact_text: str,
    fact_type: str,
    embedding: list[float],
) -> LongTermMemory:
    fact = LongTermMemory(
        user_id=user_id,
        fact_text=fact_text,
        fact_type=fact_type,
        embedding=embedding,
    )
    db.add(fact)
    await db.commit()
    await db.refresh(fact)
    return fact


async def fact_exists(
    db: AsyncSession,
    user_id: uuid.UUID,
    embedding: list[float],
    threshold: float = 0.92,
) -> bool:
    """Return True if a near-duplicate fact already exists for this user."""
    result = await db.execute(
        text(
            """
            SELECT 1
            FROM long_term_memory
            WHERE user_id = :user_id
              AND embedding IS NOT NULL
              AND 1 - (embedding <=> CAST(:embedding AS vector)) >= :threshold
            LIMIT 1
            """
        ),
        {
            "embedding": str(embedding),
            "user_id": str(user_id),
            "threshold": threshold,
        },
    )
    return result.fetchone() is not None


async def get_personal_facts(
    db: AsyncSession,
    user_id: uuid.UUID,
) -> list[dict[str, Any]]:
    """Retrieve all personal_info facts for a user (always loaded, not just semantic)."""
    result = await db.execute(
        text(
            """
            SELECT id, fact_text, fact_type
            FROM long_term_memory
            WHERE user_id = :user_id
              AND fact_type = 'personal_info'
            ORDER BY created_at DESC
            LIMIT 10
            """
        ),
        {"user_id": str(user_id)},
    )
    rows = result.fetchall()
    return [
        {"id": str(r.id), "fact_text": r.fact_text, "fact_type": r.fact_type, "score": 1.0}
        for r in rows
    ]


async def recall_facts(
    db: AsyncSession,
    user_id: uuid.UUID,
    query_embedding: list[float],
    top_k: int = 3,
) -> list[dict[str, Any]]:
    """Semantic search over long_term_memory for a specific user."""
    result = await db.execute(
        text(
            """
            SELECT id, fact_text, fact_type, created_at,
                   1 - (embedding <=> CAST(:embedding AS vector)) AS score
            FROM long_term_memory
            WHERE user_id = :user_id
              AND embedding IS NOT NULL
            ORDER BY embedding <=> CAST(:embedding AS vector)
            LIMIT :top_k
            """
        ),
        {
            "embedding": str(query_embedding),
            "user_id": str(user_id),
            "top_k": top_k,
        },
    )
    rows = result.fetchall()
    return [
        {
            "id": str(r.id),
            "fact_text": r.fact_text,
            "fact_type": r.fact_type,
            "score": float(r.score),
        }
        for r in rows
    ]


async def search_document_chunks(
    db: AsyncSession,
    query_embedding: list[float],
    top_k: int = 5,
    source_filter: str | None = None,
) -> list[dict[str, Any]]:
    """Vector similarity search over document_chunks."""
    filter_clause = "AND source_file = :source_filter" if source_filter else ""
    result = await db.execute(
        text(
            f"""
            SELECT id, source_file, section, chunk_text, chunk_index, metadata,
                   1 - (embedding <=> CAST(:embedding AS vector)) AS score
            FROM document_chunks
            WHERE embedding IS NOT NULL
            {filter_clause}
            ORDER BY embedding <=> CAST(:embedding AS vector)
            LIMIT :top_k
            """
        ),
        {
            "embedding": str(query_embedding),
            "source_filter": source_filter,
            "top_k": top_k,
        },
    )
    rows = result.fetchall()
    return [
        {
            "id": str(r.id),
            "source_file": r.source_file,
            "section": r.section or "",
            "chunk_text": r.chunk_text,
            "chunk_index": r.chunk_index,
            "score": float(r.score),
        }
        for r in rows
    ]
