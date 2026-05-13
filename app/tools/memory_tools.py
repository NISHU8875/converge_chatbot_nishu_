"""Tools: read/write long-term memory."""
from __future__ import annotations

import logging
import uuid

from langchain_core.tools import tool

from app.db.connection import AsyncSessionLocal
from app.db.repositories.memory_repo import recall_facts, save_long_term_fact
from app.retrieval.embedder import embed_one

logger = logging.getLogger(__name__)


@tool
async def recall_memory(query: str, user_id: str, top_k: int = 3) -> str:
    """Search long-term memory for facts relevant to the current query.
    Use this at the start of a turn to retrieve past context about this user.

    Args:
        query: What to search for in memory.
        user_id: The user's UUID string.
        top_k: Number of facts to return (default 3).
    """
    try:
        embedding = embed_one(query)
        uid = uuid.UUID(user_id)
        async with AsyncSessionLocal() as db:
            facts = await recall_facts(db, uid, embedding, top_k=top_k)

        if not facts:
            return "No relevant long-term memory found."

        lines = [
            f"[{f['fact_type']} | score={f['score']:.2f}] {f['fact_text']}"
            for f in facts
        ]
        return "Long-term memory:\n" + "\n".join(lines)

    except Exception as e:
        logger.error("recall_memory error: %s", e)
        return f"Memory recall error: {e}"


@tool
async def save_memory(fact_text: str, fact_type: str, user_id: str) -> str:
    """Save an important fact to long-term memory for this user.
    Use this to remember user preferences, key insights, or notable query patterns.

    fact_type options: personal_info, preference, insight, query_pattern, domain_fact

    Args:
        fact_text: The fact to remember.
        fact_type: Category of fact.
        user_id: The user's UUID string.
    """
    try:
        embedding = embed_one(fact_text)
        uid = uuid.UUID(user_id)
        async with AsyncSessionLocal() as db:
            await save_long_term_fact(db, uid, fact_text, fact_type, embedding)
        return f"Saved to memory: {fact_text}"
    except Exception as e:
        logger.error("save_memory error: %s", e)
        return f"Memory save error: {e}"
