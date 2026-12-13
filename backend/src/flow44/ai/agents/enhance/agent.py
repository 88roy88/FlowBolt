from __future__ import annotations

from collections.abc import Sequence

from flow44.ai.agents.enhance.prompts import EnhanceAgent, render_enhance
from flow44.ai.agents.routing import is_new_project
from flow44.ai.core.messages import Message
from flow44.ai.core.opik_utils import llm_metadata
from flow44.ai.core.provider import complete_chat
from flow44.ai.helpers import format_summary
from flow44.db.chat import ChatMessage, ChatRole, get_messages
from flow44.db.project import Project

HISTORY_TURNS = 3


def _is_text_turn(message: ChatMessage) -> bool:
    is_answer = message.role == ChatRole.assistant and message.raw_message is None
    return bool(message.content.strip()) and (message.role == ChatRole.user or is_answer)


def recent_turns(history: Sequence[ChatMessage]) -> list[ChatMessage]:
    text = [m for m in history if _is_text_turn(m)]
    starts = [i for i, m in enumerate(text) if m.role == ChatRole.user]
    if len(starts) < HISTORY_TURNS:
        return text
    return text[starts[-HISTORY_TURNS] :]


async def enhance_prompt(
    content: str,
    *,
    agent: EnhanceAgent,
    summary: str,
    model: str | None,
    data_source_names: list[str],
    context: str = "",
    history: Sequence[ChatMessage] = (),
) -> str:
    system_prompt = render_enhance(
        agent=agent,
        project_summary=format_summary(summary),
        data_source_names=data_source_names,
        history=recent_turns(history),
    )
    enhanced = await complete_chat(
        [Message.user(f"{content}\n\n{context}" if context else content)],
        system_prompt,
        model=model,
        metadata=llm_metadata(None, "enhance_prompt"),
    )
    return enhanced.strip()


async def enhance_with_project_context(
    content: str,
    project: Project | None,
    *,
    model: str | None,
    data_source_names: list[str],
    context: str,
) -> str:
    agent: EnhanceAgent = "plan"
    history: list[ChatMessage] = []
    if project and not await is_new_project(project.id):
        agent = "followup"
        history = await get_messages(project.id)
    return await enhance_prompt(
        content,
        agent=agent,
        summary=project.summary if project else "",
        model=model,
        data_source_names=data_source_names,
        context=context,
        history=history,
    )
