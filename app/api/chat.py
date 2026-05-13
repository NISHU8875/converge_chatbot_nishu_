import uuid as _uuid

from fastapi import APIRouter, Depends, HTTPException
from langchain_core.messages import AIMessage, HumanMessage
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.graph import run_agent
from app.config import settings
from app.db.connection import get_db
from app.db.repositories.message_repo import get_session_messages, save_message
from app.db.repositories.session_repo import (
    create_session,
    get_session,
    set_session_title,
    touch_session,
)
from app.schemas.artifact import Artifact
from app.schemas.chat import ChatRequest, ChatResponse, ToolTraceEntry
from app.schemas.citation import Citation

router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("", response_model=ChatResponse)
async def chat(body: ChatRequest, db: AsyncSession = Depends(get_db)):
    # Validate / create session
    try:
        user_uid = _uuid.UUID(body.user_uuid)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid user_uuid")

    if body.session_id:
        try:
            sid = _uuid.UUID(body.session_id)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid session_id")
        session = await get_session(db, sid)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")
    else:
        session = await create_session(db, user_uid)
        sid = session.id

    # Load history for context (last N messages)
    history = await get_session_messages(db, sid, limit=settings.short_term_window)
    lc_messages = []
    for m in history:
        if m.role == "user":
            lc_messages.append(HumanMessage(content=m.content))
        elif m.role == "assistant":
            lc_messages.append(AIMessage(content=m.content))

    lc_messages.append(HumanMessage(content=body.message))

    # Run agent
    result_state = await run_agent(
        session_id=str(sid),
        user_id=body.user_uuid,
        messages=lc_messages,
    )

    # Extract final AI response
    final_response = ""
    for msg in reversed(result_state["messages"]):
        if isinstance(msg, AIMessage) and not getattr(msg, "tool_calls", None):
            final_response = msg.content
            break

    citations = result_state.get("citations", [])
    artifact_files = result_state.get("artifact_files", [])
    query_type = result_state.get("query_type", "lookup")
    tool_trace = result_state.get("tool_trace", [])

    # Build artifact objects
    artifacts = [
        Artifact(
            artifact_type=_infer_artifact_type(f),
            filename=f,
            description=f"Generated artifact: {f}",
            session_id=str(sid),
        )
        for f in artifact_files
    ]

    # Persist messages
    await save_message(db, sid, "user", body.message)
    await save_message(
        db,
        sid,
        "assistant",
        final_response,
        citations=[c if isinstance(c, dict) else c.model_dump() for c in citations],
        artifact_paths=artifact_files,
        tool_calls=tool_trace,
    )

    # Set session title from first user message
    if not session.title:
        await set_session_title(db, sid, body.message)

    await touch_session(db, sid)

    return ChatResponse(
        session_id=str(sid),
        response=final_response,
        citations=[Citation(**c) if isinstance(c, dict) else c for c in citations],
        artifacts=artifacts,
        query_type=query_type,
        tool_trace=[
            ToolTraceEntry(
                tool_name=t.get("tool_name", ""),
                input=t.get("input", {}),
                output=t.get("output", ""),
            )
            for t in tool_trace
        ],
    )


def _infer_artifact_type(filename: str) -> str:
    if filename.endswith(".png") or filename.endswith(".jpg"):
        return "chart"
    if filename.endswith(".md") or filename.endswith(".csv"):
        return "table"
    return "summary"
