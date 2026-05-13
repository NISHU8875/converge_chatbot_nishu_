# Failure Analysis

Three inputs where the system degrades or breaks, with root cause and proposed fix.

---

## Failure 1: Cross-table Arithmetic Questions

**Input**: "What is the combined population of all three states?"

**What happens**: The agent retrieves population figures from three separate chunks. GPT-4o may compute the sum inline in text rather than writing code. If it writes code, the code must reproduce the three figures from retrieval — but the code has no direct access to the retrieved data, so it hard-codes numbers from the context window.

**Root cause**: There is no "pass data to code" bridge. The agent sees numbers in the LLM context but the Python subprocess runs in isolation. If the LLM's in-context arithmetic is correct, the answer is fine. But for complex multi-step computations, the lack of a shared data layer between retrieval and code execution is a gap.

**Proposed fix**: Add a `write_data_file` tool that serializes retrieved chunks into a temporary JSON/CSV file under `working_memory/{session_id}/data.json`. The code executor can then read this file. This creates a clean data handoff: retrieval writes → code reads.

---

## Failure 2: Tables That Span Multiple Chunks

**Input**: "Which of the 30 Karnataka districts has the lowest sex ratio?"

**What happens**: The sex ratio comparison table for all 30 districts is large enough to be split across multiple chunks during indexing. The `census_search` tool returns only the top-k chunks by cosine similarity, which may not include all 30 districts. The agent answers based on the partial data it sees, potentially returning the wrong district.

**Root cause**: The markdown chunker splits large sections at 2000 characters. A 30-row comparison table exceeds this. The chunks are retrieved by similarity — but for a "find the minimum" query, all rows are equally relevant and only the true minimum will be in the answer. If that row is in a low-ranked chunk, it won't be retrieved.

**Proposed fix**: Two approaches:
1. Keep large tables as a single chunk (current tables are already tagged to avoid mid-row splits, but size limit still applies). Increase `MAX_CHUNK_CHARS` for table-only chunks to 8000.
2. Add a `full_section_retrieval` tool that retrieves all chunks from a given source/section combination by exact match, bypassing similarity ranking. This is the right tool for "find the extreme value in a known table."

---

## Failure 3: Code Execution Writes to Wrong Path

**Input**: "Show me a bar chart of literacy rates" (when run outside Docker, with relative paths)

**What happens**: The code executor injects `_ARTIFACT_DIR` as an absolute path. But if `ARTIFACTS_DIR` is set to a relative path (`./artifacts`) in `.env`, `Path("./artifacts")` resolves relative to the Python working directory — which may differ between the FastAPI process and the subprocess. The chart is saved but to a different path than the API serves.

**Root cause**: `settings.artifacts_dir` is a `Path` object initialized from the environment variable. If it's relative, `Path.resolve()` is not called, so the absolute path depends on `os.getcwd()` of the process that created the `Settings` object. The subprocess inherits a different working directory.

**Proposed fix**: In `config.py`, call `.resolve()` on all path settings at construction time:
```python
@field_validator("artifacts_dir", "working_memory_dir", mode="after")
@classmethod
def resolve_path(cls, v: Path) -> Path:
    return v.resolve()
```
This ensures all path references are absolute and process-independent. The Docker Compose setup already uses absolute paths (`/app/artifacts`), so this only affects local dev.
