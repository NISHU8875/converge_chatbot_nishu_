# Project Progress

## All Changes Made

---

### 1. Broken venv (resolved)
- **Error**: `Fatal error in launcher: Unable to create process using '...converge-census-chatbot\venv\Scripts\python.exe'`
- **Cause**: The `venv/` folder was copied/moved from a different path; venvs embed absolute paths and are not portable.
- **Fix**: Delete and recreate the venv in the current directory, then reinstall from `requirements.txt`.
  ```powershell
  Remove-Item -Recurse -Force venv
  python -m venv venv
  .\venv\Scripts\Activate.ps1
  pip install -r requirements.txt
  ```

---

### 2. Wrong PostgreSQL driver in `.env` (resolved)
- **Error**: `sqlalchemy.exc.InvalidRequestError: The asyncio extension requires an async driver. The loaded 'psycopg2' is not async.`
- **Cause**: `.env` had `DATABASE_URL=postgresql://...` which resolves to the sync `psycopg2` driver. SQLAlchemy's async engine requires `asyncpg`.
- **Fix**: Changed to `postgresql+asyncpg://...?ssl=require`.
- **File**: [.env](.env)

---

### 3. Duplicate Streamlit widget key (resolved)
- **Error**: `streamlit.errors.StreamlitDuplicateElementKey` on `text_input` in `login_screen()`
- **Cause**: `main()` was called twice at module level — once inside `if __name__ == "__main__"` (Streamlit sets `__name__ = "__main__"`) and once as a bare `main()` on the next line. Every rerun rendered `login_screen()` twice, colliding on the same widget.
- **Fix**: Removed the redundant `if __name__ == "__main__": main()` block; kept only the single `main()` call.
- **File**: [frontend/streamlit_app.py](frontend/streamlit_app.py)

---

### 4. Long-term memory — data never saved (resolved)
- **Symptom**: User said "my name is Goutham" in session 1; session 2 bot replied "I don't have your name stored."
- **Root cause 1** (`memory_updater.py`): Only scanned the last human/AI message pair — earlier messages in the turn where personal info appeared were ignored.
- **Root cause 2** (`memory_updater.py`): Extraction prompt listed only `preference|insight|query_pattern|domain_fact` as valid types — no `personal_info`. GPT-4o-mini returned `[]` for a user's name, so nothing was ever written to the DB.
- **Root cause 3** (`memory_updater.py`): No deduplication — the same fact would accumulate across turns.
- **Root cause 4** (`agent.py`): `{{session_id}}` / `{{user_id}}` used double-braces in the template. Python `.format()` converts `{{x}}` → literal `{x}` text, so the real UUID never reached the prompt and `save_memory` / `recall_memory` tool calls were unreliable.

**Fixes:**
- `memory_updater.py`: Rewritten — scans ALL `HumanMessage` + `AIMessage` objects in the turn; adds `personal_info` as a mandatory extraction type with explicit "MUST extract names" instruction; strips markdown code fences from LLM response before JSON parsing; skips near-duplicates (`cosine ≥ 0.92`) via `fact_exists()`.
- `memory_repo.py`: Added `fact_exists(db, uid, embedding, threshold)` for deduplication before every write; added `get_personal_facts(db, uid)` to fetch all `personal_info` rows by direct filter (no embedding needed).
- `load_memory.py`: Rewritten — always loads `personal_info` facts first (user-level, always relevant regardless of query topic), then adds top-K semantic search results for other fact types; merges and deduplicates before building context.
- `agent.py`: Fixed double-brace bug; added rules 8 & 9 for explicit memory tool use.
- `memory_tools.py`: Added `personal_info` to documented `fact_type` options.

---

### 5. Long-term memory — data saved but agent ignores it (resolved)
- **Symptom**: `long_term_memory` table had "User's name is Goutham." stored, but bot still replied "I don't have your name."
- **Root cause 1** (`memory_repo.py`): `recall_facts()` had `AND fact_type != 'personal_info'` — added for dedup purposes in `load_memory_node` but also excluded personal_info from the `recall_memory` tool's search. Tool returned empty results.
- **Root cause 2** (`agent.py`): Rule 9 told the agent to call `recall_memory` for personal questions. The tool returned nothing (see above), so the agent denied knowing the name — even though the context was already in the system prompt.
- **Root cause 3** (`agent.py`): `{long_term_context}` was placed at the bottom of the system prompt after all rules. The model followed rules first, called `recall_memory`, got nothing, and never reached the context at the bottom.

**Fixes:**
- `memory_repo.py`: Removed `AND fact_type != 'personal_info'` exclusion from `recall_facts`. Deduplication in `load_memory_node` already handles duplicates via the `seen` set.
- `agent.py`: Moved `{long_term_context}` to the **top** of the system prompt inside a clearly labelled `=== LONG-TERM MEMORY ===` block so it is the first thing the model reads.
- `agent.py`: Rewrote Rule 9 — "read the LONG-TERM MEMORY section above first; do NOT call `recall_memory` for info already listed there."
- `load_memory.py`: Added structured logging (`INFO load_memory: N personal facts for user <uuid>`) so memory loads are visible in the FastAPI console.

---

## Files Changed

| File | Changes |
|---|---|
| [.env](.env) | `DATABASE_URL` driver changed to `asyncpg` |
| [frontend/streamlit_app.py](frontend/streamlit_app.py) | Removed duplicate `main()` call |
| [app/agents/nodes/memory_updater.py](app/agents/nodes/memory_updater.py) | Full rewrite: all-message scan, `personal_info` type, deduplication, JSON fence stripping |
| [app/agents/nodes/load_memory.py](app/agents/nodes/load_memory.py) | Full rewrite: always-load personal facts + semantic search + dedup merge + logging |
| [app/agents/nodes/agent.py](app/agents/nodes/agent.py) | Fixed double-brace bug; moved `long_term_context` to top; rewrote rules 8 & 9 |
| [app/db/repositories/memory_repo.py](app/db/repositories/memory_repo.py) | Added `fact_exists()`, `get_personal_facts()`; removed `personal_info` exclusion from `recall_facts` |
| [app/tools/memory_tools.py](app/tools/memory_tools.py) | Added `personal_info` to `fact_type` options in docstring |

---

---

### 6. Deployment setup — GitHub + Render (FastAPI) + Streamlit Cloud (frontend)

**Architecture:**
- FastAPI backend → **Render Web Service** (Docker-based, same account as Render PostgreSQL DB)
- Streamlit frontend → **Streamlit Cloud** (connects directly to GitHub repo)
- Database → **Render PostgreSQL** (already running, unchanged)

**Files created / modified:**

| File | What it does |
|---|---|
| [`Dockerfile`](Dockerfile) | Added missing `CMD` — container had no entrypoint and would crash on Render. Uses `${PORT:-8000}` so Render's injected `$PORT` is respected; falls back to 8000 for local `docker run`. |
| [`render.yaml`](render.yaml) | New — tells Render to build from Dockerfile and sets all env vars. `OPENAI_API_KEY` and `DATABASE_URL` are marked `sync: false` (must be set manually in Render dashboard, never committed). |
| [`frontend/requirements.txt`](frontend/requirements.txt) | New — Streamlit Cloud looks for `requirements.txt` in the same folder as the app file. Contains only `streamlit` + `requests` (≈2 MB). The root `requirements.txt` has `torch` (700 MB+) which would time out on Streamlit Cloud. |
| [`.gitignore`](.gitignore) | Added `.streamlit/secrets.toml` — Streamlit secrets file must never be committed. |
| [`.env.example`](.env.example) | Added `BACKEND_URL` and corrected `DATABASE_URL` format note. |

**Step-by-step deployment:**

#### Step 1 — Push to GitHub
```powershell
git init
git add .
git commit -m "Initial commit: Census Q&A Chatbot"
# Create a new repo on github.com, then:
git remote add origin https://github.com/<your-username>/<repo-name>.git
git branch -M main
git push -u origin main
```

#### Step 2 — Deploy FastAPI on Render
1. Go to [render.com](https://render.com) → **New → Web Service**
2. Connect your GitHub repo
3. Render detects `render.yaml` automatically — select **census-chatbot-api**
4. In the service settings → **Environment** → add:
   - `OPENAI_API_KEY` = your real key
   - `DATABASE_URL` = `postgresql+asyncpg://...?ssl=require` (your Render DB URL)
5. Deploy — Render builds the Docker image (includes sentence-transformer model baked in)
6. Copy the service URL: `https://census-chatbot-api.onrender.com`

#### Step 3 — Deploy Streamlit on Streamlit Cloud
1. Go to [share.streamlit.io](https://share.streamlit.io) → **New app**
2. Connect GitHub repo
3. Set **Main file path**: `frontend/streamlit_app.py`
4. Streamlit Cloud auto-detects `frontend/requirements.txt` (only 2 packages — fast build)
5. Go to **Advanced settings → Secrets** and add:
   ```toml
   BACKEND_URL = "https://census-chatbot-api.onrender.com"
   ```
6. Deploy

---

## Current Status

| Component | Status |
|---|---|
| FastAPI backend — local | Running |
| Streamlit frontend — local | Running |
| Database (Render PostgreSQL + asyncpg) | Connected |
| Long-term memory — write (extraction + dedup) | Fixed |
| Long-term memory — read (always-load personal + semantic) | Fixed |
| Long-term memory — agent prompt injection | Fixed |
| Dockerfile | Fixed (CMD added) |
| Render deployment config | Ready (`render.yaml`) |
| Streamlit Cloud deployment config | Ready (`frontend/requirements.txt`) |
