import logging
from collections.abc import Awaitable, Callable
from typing import Any

from flow44.db.project import get_project, rename_project

logger = logging.getLogger(__name__)

DEFAULT_PROJECT_NAMES = frozenset({"Untitled", "ללא שם"})
_MAX_PROJECT_NAME_CHARS = 40


def clean_project_name(raw: str) -> str:
    name = " ".join(raw.split()).strip(" \t\"'`“”‘’«».,;:!?-")
    return name[:_MAX_PROJECT_NAME_CHARS].rstrip()


async def is_untitled(project_id: str) -> bool:
    project = await get_project(project_id)
    return project is not None and project.name.strip() in DEFAULT_PROJECT_NAMES


async def apply_suggested_name(
    project_id: str, suggested: str, emit: Callable[[dict[str, Any]], Awaitable[None]]
) -> None:
    name = clean_project_name(suggested)
    if not name:
        return
    try:
        if not await is_untitled(project_id):
            return
        await rename_project(project_id, name)
        await emit({"type": "project_renamed", "name": name})
    except Exception:
        logger.exception("[naming] Auto-naming project %s failed", project_id)
