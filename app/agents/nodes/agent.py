"""Node: main ReAct LLM node with tool calling."""
from __future__ import annotations

from langchain_core.messages import SystemMessage
from langchain_openai import ChatOpenAI

from app.agents.state import AgentState
from app.config import settings
from app.tools.census_search import census_search
from app.tools.code_runner import execute_python
from app.tools.memory_tools import recall_memory, save_memory
from app.tools.template_reader import read_template

TOOLS = [census_search, execute_python, read_template, recall_memory, save_memory]

SYSTEM_PROMPT = """You are a knowledgeable assistant for Indian Census 2011 data.
You have access to data from three states: Karnataka, Odisha, and Madhya Pradesh (MP).

=== LONG-TERM MEMORY (what you know about this user) ===
{long_term_context}
=== END LONG-TERM MEMORY ===

Your tools:
- census_search: search census documents for relevant data (ALWAYS cite sources)
- execute_python: run Python code for computations, charts (matplotlib), and tables (tabulate/pandas)
- read_template: read artifact templates before generating chart/table code
- recall_memory: search long-term memory for additional user context not already listed above
- save_memory: save important facts or user preferences to long-term memory

Rules:
1. ALWAYS call census_search before answering factual questions about census data.
2. For charts or tables, call read_template first, then generate code, then call execute_python.
3. Every factual claim must trace to a [SOURCE: ...] chunk returned by census_search.
4. If data is not in the census documents, say so — do not hallucinate.
5. For code that errors, read the error and retry (maximum {max_retries} times).
6. The session_id for code execution is: {session_id}
7. The user_id for memory tools is: {user_id}
8. If the user tells you their name or any personal detail, call save_memory immediately.
9. For personal questions (name, preferences, interests), READ the LONG-TERM MEMORY section above first — it already has all stored personal facts. Do NOT call recall_memory for info already listed there.
""".strip()


def build_llm() -> ChatOpenAI:
    return ChatOpenAI(
        model=settings.openai_model,
        temperature=settings.temperature,
        max_tokens=settings.max_tokens,
        api_key=settings.openai_api_key,
    ).bind_tools(TOOLS)


_llm: ChatOpenAI | None = None


def get_llm() -> ChatOpenAI:
    global _llm
    if _llm is None:
        _llm = build_llm()
    return _llm


async def agent_node(state: AgentState) -> dict:
    """Call the LLM with current state and tools."""
    system_content = SYSTEM_PROMPT.format(
        max_retries=settings.max_code_retries,
        session_id=state["session_id"],
        user_id=state.get("user_id", ""),
        long_term_context=state.get("long_term_context", ""),
    )

    messages = [SystemMessage(content=system_content)] + list(state["messages"])
    response = await get_llm().ainvoke(messages)

    trace = state.get("tool_trace", [])
    if hasattr(response, "tool_calls") and response.tool_calls:
        for tc in response.tool_calls:
            trace.append({"tool_name": tc["name"], "input": tc["args"], "output": ""})

    return {"messages": [response], "tool_trace": trace}
