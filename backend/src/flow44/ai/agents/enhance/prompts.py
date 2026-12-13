from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from jinja2 import Environment, FileSystemLoader

from flow44.db.chat import ChatMessage

EnhanceAgent = Literal["plan", "followup"]

_templates_dir = Path(__file__).parent / "templates"
_env = Environment(  # noqa: S701 — templates are LLM prompts, not HTML; autoescape would break them
    loader=FileSystemLoader(str(_templates_dir)),
    trim_blocks=True,
    lstrip_blocks=True,
)


def render_enhance(
    *,
    agent: EnhanceAgent,
    project_summary: str = "",
    data_source_names: list[str] | None = None,
    history: Sequence[ChatMessage] = (),
) -> str:
    return _env.get_template(f"enhance_{agent}.jinja2").render(
        project_summary=project_summary,
        data_source_names=data_source_names or [],
        history=history,
    )
