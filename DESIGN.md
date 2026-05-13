# Design Document — Census Q&A Chatbot

## Problem Shape

Three distinct query types require different agent behaviours:

| Type | Example | What the agent must do |
|------|---------|------------------------|
| Lookup | "What is the literacy rate in Yadgir?" | Retrieve → cite → answer |
| Summary | "Summarize key findings for Odisha" | Retrieve multiple chunks → synthesize |
| Artifact | "Show a bar chart comparing populations" | Retrieve → read template → generate + execute code → render |

A single LLM call cannot reliably handle all three. The system needs an agentic loop where the model decides which tools to invoke, in what order, based on the query.

---

## Architecture Decisions

### 1. LangGraph for Agent Orchestration

**Choice**: LangGraph `StateGraph` with a ReAct-style tool loop.

**Why**: LangGraph makes agent topology explicit and auditable. The graph shows exactly which nodes run, in what order, and under what conditions. This is easier to debug than opaque agent loops (e.g. `AgentExecutor`). Built-in `add_messages` reducer handles message accumulation correctly across turns.

**Graph flow**:
```
START → load_memory → agent → (tool_calls?) → tools → agent → ...
                                                    → citation_builder → memory_updater → response_formatter → END
```

**Alternative considered**: LangChain `AgentExecutor`. Rejected because it hides the loop structure and makes it harder to inject custom nodes (like `load_memory` and `memory_updater`).

### 2. Render PostgreSQL + pgvector as Unified Store

**Choice**: One hosted PostgreSQL instance (Render) handles RAG document chunks, session memory, and long-term memory.

**Why**: Avoids running a separate vector database (ChromaDB, Pinecone) and eliminates the local `db` Docker container. Render's PostgreSQL has pgvector pre-available, is accessible from any machine, and means `docker compose up` needs zero local DB setup.

**Connection string** (asyncpg driver + SSL required by Render):
```
postgresql+asyncpg://<user>:<password>@<host>.render.com/<dbname>?ssl=require
```

**Engine tuning for Render free tier** (max 25 connections):
```python
create_async_engine(url, pool_size=5, max_overflow=10,
                    pool_pre_ping=True, pool_recycle=300)
```
- `pool_pre_ping` — detects connections Render killed after 5 min idle
- `pool_recycle=300` — proactively replaces connections before Render drops them

**Schema** (auto-applied on first startup — no manual SQL needed):
- `document_chunks` — census text with `vector(384)` embeddings
- `users` — identity: `SHA-256(display_id)` → UUID
- `sessions` / `messages` — short-term conversation history per user
- `long_term_memory` — cross-session facts with `vector(384)` for semantic recall

**Auto-init in `app/main.py` lifespan**:
```python
await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
await conn.run_sync(Base.metadata.create_all)
```
This runs on every startup and is fully idempotent — safe to restart without re-creating tables.

### 3. Filesystem as Working Memory

**Choice**: Every code file and tool trace is written to disk under `working_memory/{session_id}/`.

**Why**: The assignment explicitly asks for "filesystem as working memory." Writing code to disk before executing it means:
- The code is auditable (not ephemeral)
- The trace.jsonl file captures the full tool call history per session
- Artifacts (charts, tables) persist under `artifacts/{session_id}/` and are served via FastAPI's StaticFiles

### 4. Declarative Artifact Templates

**Choice**: Markdown files in `artifact_templates/` describe how to produce each output type. The agent reads these before generating code.

**Why**: Decouples the "how to make a chart" knowledge from the LLM's prompt. Templates can be updated without redeploying. The agent reads `bar_chart.md`, sees the exact pattern to follow, and generates code that conforms to it — rather than hallucinating matplotlib idioms.

**Alternative**: Hardcode chart generation logic as Python functions. Rejected because it prevents the agent from writing code "as reasoning" — the assignment specifically asks for agents that write and execute code, not just call pre-built functions.

### 5. Two-Tier Memory

**Short-term** (per session):
- LangGraph `AgentState.messages` holds the full conversation for the current turn
- PostgreSQL `messages` table persists this across restarts
- Last 20 messages loaded as context on each turn

**Long-term** (cross-session):
- After each assistant response, `memory_updater` uses `gpt-4o-mini` to extract 0–2 saveable facts
- Facts are embedded and stored in `long_term_memory` with pgvector
- At turn start, `load_memory` runs semantic search and injects top-3 relevant facts as system context
- This enables the agent to remember user preferences (e.g. "User prefers bar charts") across sessions

### 6. User Identity via Deterministic UUID

**Choice**: `SHA-256(display_id.lower().strip())` → UUID. No passwords.

**Why**: For a demo system, this gives persistent identity without authentication complexity. The same string always maps to the same UUID, so users can re-enter their ID on any device and recover their history. The display_id string is user-friendly; the UUID is what the database stores internally.

### 7. subprocess for Code Execution

**Choice**: `subprocess.run(["python", code_file], capture_output=True, timeout=30)`.

**Why**: Simple, reliable, captures both stdout and stderr. The 30-second timeout prevents runaway code. Errors are returned to the agent as part of tool output, so the agent can retry with a corrected version (up to 3 times).

**Alternative considered**: RestrictedPython. Rejected because it doesn't support all stdlib modules (e.g. pathlib) and adds complexity without proportionate security benefit for a controlled demo environment.

### 8. OpenAI GPT-4o + sentence-transformers

**LLM**: GPT-4o — best tool use reliability, reliable JSON extraction for memory facts.

**Embeddings**: `all-MiniLM-L6-v2` (384 dimensions) — free, local, fast on CPU, good quality for dense retrieval. Baked into the Docker image at build time to avoid download latency at runtime.

---

## Citation Design

Every call to `census_search` returns chunks prefixed with:
```
[SOURCE: Karnataka | SECTION: Chapter 3 > Literacy | CHUNK_ID: abc-123 | SCORE: 0.92]
```

The `citation_builder` node scans all `ToolMessage` content for these markers and builds `Citation` objects that are returned to the frontend. This makes citations automatic and consistent — the agent doesn't need to be prompted to cite; the structure is baked into the tool output format.

---

## Running the System (Render PostgreSQL)

The database is hosted on Render — no local Postgres container is needed.

### Prerequisites
- Python 3.11+
- Docker + Docker Compose (for containerised run)
- OpenAI API key
- The Render DB is already provisioned at:
  `dpg-d829t11kh4rs73c1kr3g-a.singapore-postgres.render.com/census_db_qnls`

---

### Option A — Docker Compose (recommended)

```bash
# 1. Copy env file and fill in your OpenAI key
cp .env.example .env
# Open .env and set:  OPENAI_API_KEY=sk-...

# 2. Build and start (app + frontend — no local db container)
docker compose up --build
```

- Chatbot UI → http://localhost:8501
- API docs  → http://localhost:8000/docs
- Health    → http://localhost:8000/health

On **first run** the app automatically:
1. Connects to Render PostgreSQL via SSL
2. Runs `CREATE EXTENSION IF NOT EXISTS vector`
3. Creates all five tables (`users`, `sessions`, `messages`, `document_chunks`, `long_term_memory`)
4. Chunks + embeds the three census markdown files and inserts them into `document_chunks` (~2–3 min)

Subsequent starts skip step 4 (index already populated).

---

### Option B — Local Python (no Docker)

```bash
# 1. Create and activate a virtual environment
python -m venv venv
venv\Scripts\activate          # Windows
# source venv/bin/activate     # Mac/Linux

# 2. Install dependencies
pip install -r requirements.txt

# 3. Set up environment
cp .env.example .env
# Open .env and set:  OPENAI_API_KEY=sk-...
# DATABASE_URL is already set to the Render URL — no change needed

# 4. Start the API (terminal 1)
uvicorn app.main:app --reload

# 5. Start the frontend (terminal 2)
streamlit run frontend/streamlit_app.py
```

- Chatbot UI → http://localhost:8501
- API        → http://localhost:8000

---

### Option C — Run tests only (no DB required for most tests)

```bash
pip install -r requirements.txt
pytest tests/ -v
```

Tests that hit the DB are mocked — only `test_retrieval.py` embedder tests require the model download (~80 MB, cached after first run).

---

### Environment Variables (`.env`)

| Variable | Required | Description |
|---|---|---|
| `OPENAI_API_KEY` | **Yes** | Your OpenAI key (`sk-...`) |
| `DATABASE_URL` | Pre-filled | Render PostgreSQL — asyncpg + ssl=require |
| `CENSUS_DATA_DIR` | Optional | Path to census `.md` files (default `./data/census`) |
| `ARTIFACTS_DIR` | Optional | Where charts/tables are saved (default `./artifacts`) |
| `WORKING_MEMORY_DIR` | Optional | Code + trace files (default `./working_memory`) |
| `OPENAI_MODEL` | Optional | Default `gpt-4o` |
| `CODE_EXEC_TIMEOUT` | Optional | Subprocess timeout in seconds (default `30`) |

---

### Verifying the Render DB connection

```bash
# Quick connection test (after setting up .env)
python -c "
import asyncio, asyncpg, os
from dotenv import load_dotenv
load_dotenv()
url = os.getenv('DATABASE_URL').replace('postgresql+asyncpg','postgresql')
async def test():
    conn = await asyncpg.connect(url)
    ver = await conn.fetchval('SELECT version()')
    print('Connected:', ver[:50])
    await conn.close()
asyncio.run(test())
"
```

---

## Shortcuts and What I'd Do With More Time

1. **Auth**: The current user identity uses SHA-256 as a password-free convenience. Production would need OAuth or at least a PIN.

2. **Streaming**: The `/chat` endpoint returns a full response synchronously. A streaming endpoint (Server-Sent Events) would give faster perceived latency for long responses.

3. **Evaluation harness**: I'd add a golden-set evaluator that runs 20 known Q&A pairs and checks citation accuracy and answer quality.

4. **Chunk re-ranking**: Current RAG uses cosine similarity only. Adding a cross-encoder re-ranker (e.g. `ms-marco-MiniLM-L-6-v2`) would improve precision for factual lookups.

5. **Async code execution**: Currently synchronous in the tool. A proper implementation would run code in a thread pool or an isolated container.

6. **Index refresh**: The current indexer runs once on startup if empty. A proper system would watch for file changes and re-index incrementally.
