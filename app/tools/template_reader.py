"""Tool: read declarative artifact templates."""
from __future__ import annotations

import logging
from pathlib import Path

from langchain_core.tools import tool

from app.config import settings

logger = logging.getLogger(__name__)

AVAILABLE_TEMPLATES = [
    "bar_chart",
    "line_chart",
    "comparison_table",
    "district_summary",
]


@tool
def read_template(template_name: str) -> str:
    """Read an artifact template that describes how to produce a specific output type.
    Read the relevant template BEFORE generating code for charts or tables.

    Available templates: bar_chart, line_chart, comparison_table, district_summary

    Args:
        template_name: One of: bar_chart, line_chart, comparison_table, district_summary
    """
    name = template_name.strip().lower().replace(" ", "_").replace("-", "_")
    if name not in AVAILABLE_TEMPLATES:
        return (
            f"Unknown template '{template_name}'. "
            f"Available: {', '.join(AVAILABLE_TEMPLATES)}"
        )

    path = settings.templates_dir / f"{name}.md"
    if not path.exists():
        return f"Template file not found: {path}"

    return path.read_text(encoding="utf-8")
