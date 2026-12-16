import logging
from typing import Any

from opik import track

from flow44.ai.agents.template_paths import TEMPLATE_PROMPTS_PATH
from flow44.ai.core.messages import Message
from flow44.ai.core.opik_utils import record_span_error
from flow44.ai.core.provider import complete_chat
from flow44.db.events import emit_transient
from flow44.sandbox.main import PnpmSandbox

logger = logging.getLogger(__name__)

SUMMARY_PATH = "SUMMARY.md"

SUMMARY_UPDATE_PROMPT = (TEMPLATE_PROMPTS_PATH / "project_summary.md").read_text(encoding="utf-8")


async def read_summary_file(sandbox: PnpmSandbox) -> str | None:
    try:
        return await sandbox.read_file(SUMMARY_PATH)
    except FileNotFoundError:
        return None


@track(name="update-summary", ignore_arguments=["sandbox"])  # type: ignore[untyped-decorator]
async def update_summary_file(
    sandbox: PnpmSandbox, *, previous: str, changes: str, model: str | None, metadata: dict[str, Any]
) -> None:
    try:
        content = await complete_chat(
            [Message.user(f"# Previous SUMMARY.md\n\n{previous}\n\n# Changes\n\n{changes}")],
            SUMMARY_UPDATE_PROMPT,
            model=model,
            metadata=metadata,
        )
        content = content.strip().removeprefix("```markdown").removeprefix("```").removesuffix("```").strip()
        if not content:
            return
        await sandbox.write_file(SUMMARY_PATH, content)
        await emit_transient(sandbox.project_id, {"type": "file", "path": SUMMARY_PATH, "content": content})
    except Exception as exc:
        logger.exception("[summary] SUMMARY.md update failed")
        record_span_error(exc)
