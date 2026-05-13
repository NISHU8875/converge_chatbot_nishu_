"""Markdown-aware text splitter that preserves heading context."""
from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class Chunk:
    source_file: str
    section: str
    chunk_text: str
    chunk_index: int
    metadata: dict = field(default_factory=dict)


_HEADING_RE = re.compile(r"^(#{1,4})\s+(.+)$", re.MULTILINE)
_TABLE_ROW_RE = re.compile(r"^\|")
MAX_CHUNK_CHARS = 2000
OVERLAP_CHARS = 200


def _split_large_text(text: str, max_chars: int, overlap: int) -> list[str]:
    """Split text that exceeds max_chars with overlap."""
    parts: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + max_chars, len(text))
        # Try to break at a newline
        if end < len(text):
            nl = text.rfind("\n", start, end)
            if nl > start:
                end = nl
        parts.append(text[start:end].strip())
        start = end - overlap if end - overlap > start else end
    return [p for p in parts if p]


def chunk_markdown(source_file: str, content: str) -> list[Chunk]:
    """Split a markdown document into contextual chunks."""
    chunks: list[Chunk] = []
    lines = content.split("\n")
    heading_stack: list[str] = []
    current_lines: list[str] = []
    chunk_index = 0

    def _flush(section: str) -> None:
        nonlocal chunk_index
        text = "\n".join(current_lines).strip()
        if not text:
            return
        if len(text) <= MAX_CHUNK_CHARS:
            chunks.append(Chunk(
                source_file=source_file,
                section=section,
                chunk_text=text,
                chunk_index=chunk_index,
            ))
            chunk_index += 1
        else:
            for sub in _split_large_text(text, MAX_CHUNK_CHARS, OVERLAP_CHARS):
                chunks.append(Chunk(
                    source_file=source_file,
                    section=section,
                    chunk_text=sub,
                    chunk_index=chunk_index,
                ))
                chunk_index += 1

    current_section = source_file

    for line in lines:
        m = _HEADING_RE.match(line)
        if m:
            level = len(m.group(1))
            title = m.group(2).strip()
            _flush(current_section)
            current_lines.clear()
            # Update heading stack
            heading_stack = heading_stack[: level - 1]
            heading_stack.append(title)
            current_section = " > ".join(heading_stack)
        else:
            current_lines.append(line)

    _flush(current_section)
    return chunks
