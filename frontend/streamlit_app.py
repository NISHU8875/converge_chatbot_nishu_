"""Streamlit frontend for the Census Q&A Chatbot."""
from __future__ import annotations

import os
from pathlib import Path

import requests
import streamlit as st

BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:8000")

st.set_page_config(
    page_title="Census Q&A Chatbot",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)


# ── Helpers ─────────────────────────────────────────────────────────────────

def api_post(path: str, body: dict) -> dict | None:
    try:
        r = requests.post(f"{BACKEND_URL}{path}", json=body, timeout=120)
        r.raise_for_status()
        return r.json()
    except requests.RequestException as e:
        st.error(f"API error: {e}")
        return None


def api_get(path: str) -> dict | list | None:
    try:
        r = requests.get(f"{BACKEND_URL}{path}", timeout=30)
        r.raise_for_status()
        return r.json()
    except requests.RequestException as e:
        st.error(f"API error: {e}")
        return None


def load_session_history(session_id: str) -> list[dict]:
    data = api_get(f"/sessions/{session_id}/history")
    return data or []


def fetch_user_sessions(user_uuid: str) -> list[dict]:
    data = api_get(f"/users/{user_uuid}/sessions")
    return data or []


# ── Login Screen ─────────────────────────────────────────────────────────────

def login_screen() -> None:
    st.title("📊 Census Q&A Chatbot")
    st.markdown("Ask questions about Indian Census 2011 data for Karnataka, Odisha & Madhya Pradesh.")
    st.divider()

    col1, col2, col3 = st.columns([1, 2, 1])
    with col2:
        st.subheader("Enter your User ID to continue")
        display_id = st.text_input(
            "User ID",
            placeholder="e.g. alice or john_doe",
            label_visibility="collapsed",
            key="login_user_id",
        )
        if st.button("Continue →", type="primary", use_container_width=True):
            if not display_id.strip():
                st.warning("Please enter a User ID.")
                return

            data = api_post("/users/login", {"display_id": display_id.strip()})
            if data:
                st.session_state.user_uuid = data["user_uuid"]
                st.session_state.display_id = data["display_id"]
                st.session_state.is_new_user = data["is_new"]
                st.session_state.current_session_id = None
                st.session_state.chat_messages = []
                st.rerun()


# ── Sidebar ──────────────────────────────────────────────────────────────────

def render_sidebar() -> None:
    with st.sidebar:
        st.markdown(f"### 👤 {st.session_state.display_id}")

        if st.button("Logout", use_container_width=True):
            for key in ["user_uuid", "display_id", "current_session_id", "chat_messages"]:
                st.session_state.pop(key, None)
            st.rerun()

        st.divider()

        if st.button("➕ New Chat", use_container_width=True, type="primary"):
            st.session_state.current_session_id = None
            st.session_state.chat_messages = []
            st.rerun()

        st.markdown("#### Past Sessions")
        sessions = fetch_user_sessions(st.session_state.user_uuid)
        for s in sessions:
            title = s.get("title") or "Untitled"
            title_short = title[:40] + "…" if len(title) > 40 else title
            if st.button(title_short, key=s["session_id"], use_container_width=True):
                st.session_state.current_session_id = s["session_id"]
                st.session_state.chat_messages = _load_chat_messages(s["session_id"])
                st.rerun()


def _load_chat_messages(session_id: str) -> list[dict]:
    history = load_session_history(session_id)
    messages = []
    for m in history:
        messages.append(
            {
                "role": m["role"],
                "content": m["content"],
                "citations": m.get("citations", []),
                "artifact_paths": m.get("artifact_paths", []),
            }
        )
    return messages


# ── Chat Screen ───────────────────────────────────────────────────────────────

def render_chat() -> None:
    st.title("📊 Census Q&A Chatbot")

    if st.session_state.get("is_new_user"):
        st.success(
            f"Welcome! Your User ID is: **{st.session_state.display_id}**. "
            "Remember it to continue your sessions later."
        )
        st.session_state.is_new_user = False
    else:
        st.info(f"Welcome back, **{st.session_state.display_id}**!")

    # Render chat history
    chat_container = st.container()
    with chat_container:
        for msg in st.session_state.get("chat_messages", []):
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])

                if msg.get("citations"):
                    with st.expander(f"📎 {len(msg['citations'])} citation(s)"):
                        for c in msg["citations"]:
                            st.markdown(
                                f"**{c.get('source_file', '')}** › {c.get('section', '')}"
                            )
                            st.caption(c.get("snippet", ""))
                            st.divider()

                for path in msg.get("artifact_paths", []):
                    _render_artifact(path, msg.get("session_id", ""))

    # Input box
    user_input = st.chat_input("Ask about census data…")
    if user_input:
        _send_message(user_input)


def _render_artifact(filename: str, session_id: str) -> None:
    """Render a chart (image) or table (markdown) artifact inline."""
    artifact_url = f"{BACKEND_URL}/artifacts/{session_id}/{filename}"
    if filename.endswith(".png") or filename.endswith(".jpg"):
        try:
            resp = requests.get(artifact_url, timeout=10)
            if resp.status_code == 200:
                st.image(resp.content, caption=filename)
        except Exception:
            st.caption(f"[Chart: {filename}]")
    elif filename.endswith(".md"):
        try:
            resp = requests.get(artifact_url, timeout=10)
            if resp.status_code == 200:
                st.markdown(resp.text)
        except Exception:
            st.caption(f"[Table: {filename}]")
    else:
        st.caption(f"[Artifact: {filename}]")


def _send_message(user_input: str) -> None:
    session_id = st.session_state.get("current_session_id")

    # Optimistically show user message
    st.session_state.chat_messages.append(
        {"role": "user", "content": user_input, "citations": [], "artifact_paths": []}
    )

    with st.spinner("Thinking…"):
        payload = {
            "user_uuid": st.session_state.user_uuid,
            "message": user_input,
        }
        if session_id:
            payload["session_id"] = session_id

        data = api_post("/chat", payload)

    if not data:
        st.session_state.chat_messages.pop()
        return

    st.session_state.current_session_id = data["session_id"]

    assistant_msg = {
        "role": "assistant",
        "content": data["response"],
        "citations": data.get("citations", []),
        "artifact_paths": [a["filename"] for a in data.get("artifacts", [])],
        "session_id": data["session_id"],
        "tool_trace": data.get("tool_trace", []),
    }
    st.session_state.chat_messages.append(assistant_msg)

    # Show tool trace if present
    if data.get("tool_trace"):
        with st.expander("🔧 Tool Trace", expanded=False):
            for entry in data["tool_trace"]:
                st.markdown(f"**`{entry['tool_name']}`**")
                st.json(entry.get("input", {}))
                if entry.get("output"):
                    st.code(entry["output"][:500], language="text")
                st.divider()

    st.rerun()


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    if "user_uuid" not in st.session_state:
        login_screen()
    else:
        render_sidebar()
        render_chat()


main()
