from collections.abc import Awaitable, Callable

from flow44.services.versioning import service as versioning
from flow44.services.versioning.git import Git


async def run_as_platform_update(project_id: str, operation: Callable[[], Awaitable[str]]) -> str:
    git = Git(project_id)
    has_repo = await git.is_repo()
    if has_repo and (git.is_detached() or await git.is_dirty()):
        return "skipped: previewing or unsaved edits"

    result = await operation()
    if has_repo:
        await versioning.save_version(project_id, message=versioning.PLATFORM_UPDATE_MESSAGE, author="system")
    return result
