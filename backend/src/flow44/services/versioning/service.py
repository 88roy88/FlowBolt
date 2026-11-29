from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager, suppress
from dataclasses import asdict
from datetime import datetime
from typing import Any

from flow44.ai.agents.file_diffs import FileDiff
from flow44.db.chat import ChatRole, save_message, trim_messages_after
from flow44.db.events import AgentEvent, count_versions, emit_event, emit_transient, get_versions, trim_events_after
from flow44.db.heartbeat import is_run_active, try_claim_run
from flow44.db.locks import LockNamespace, LockTimeout, advisory_lock
from flow44.services.logging import log_bi_event
from flow44.services.versioning.git import Git

logger = logging.getLogger(__name__)

_SCAFFOLD_MESSAGE = "Version 0 — blank scaffold"
_TURN_MESSAGE = "AI changes"
_USER_EDITS_MESSAGE = "Your edits"
PLATFORM_UPDATE_MESSAGE = "Platform update"

_MESSAGES = {
    "run_active": "Can't edit while the AI is working",
    "previewing": "Restore this version before editing",
    "dirty_workspace": "You have unsaved edits",
    "busy": "Another change is in progress, try again",
}

_MAX_DIFF_CHARS = 100_000


class UnknownVersionError(RuntimeError):
    pass


class WorkspaceLocked(RuntimeError):
    def __init__(self, code: str, files: list[str] | None = None) -> None:
        super().__init__(code)
        self.payload = {
            "type": "version_error",
            "code": code,
            "message": _MESSAGES[code],
            "files": files or [],
        }


# -- The lock --


async def _not_busy(project_id: str, git: Git) -> None:
    if await is_run_active(project_id):
        raise WorkspaceLocked("run_active")


async def _not_detached(project_id: str, git: Git) -> None:
    if git.is_detached():
        raise WorkspaceLocked("previewing")


async def _not_dirty(project_id: str, git: Git) -> None:
    if await git.is_dirty():
        raise WorkspaceLocked("dirty_workspace", await git.changed_files())


Precondition = Callable[[str, Git], Awaitable[None]]


async def _ensure_repo(project_id: str, git: Git) -> None:
    if await git.is_repo():
        return
    sha = await git.init(_SCAFFOLD_MESSAGE)
    if sha:
        await _emit_committed(project_id, sha)


@asynccontextmanager
async def _workspace_lock(project_id: str) -> AsyncIterator[None]:
    try:
        async with advisory_lock(LockNamespace.workspace, project_id):
            yield
    except LockTimeout:
        raise WorkspaceLocked("busy") from None


@asynccontextmanager
async def _locked_workspace(project_id: str, preconditions: Sequence[Precondition] = ()) -> AsyncIterator[Git]:
    async with _workspace_lock(project_id):
        git = Git(project_id)
        # Under this lock no live git of ours can hold it; one left behind was SIGKILLed mid-command (pod restart).
        git.clear_stale_lock()
        await _ensure_repo(project_id, git)
        for check in preconditions:
            await check(project_id, git)
        try:
            yield git
        except Exception:
            with suppress(Exception):
                await _emit_current_version(project_id, git)
            raise


# -- Reading the version list --


def _find(versions: list[AgentEvent], commit_sha: str) -> AgentEvent | None:
    return next((v for v in versions if v.payload["commit_sha"] == commit_sha), None)


def _version_number(versions: list[AgentEvent], commit_sha: str) -> int:
    return next(i for i, v in enumerate(versions) if v.payload["commit_sha"] == commit_sha)


def _newest_sha(versions: list[AgentEvent]) -> str | None:
    return versions[-1].payload["commit_sha"] if versions else None


def _commit_message(number: int, message: str) -> str:
    return f"Version {number} — {message}"


# -- Telling clients --


async def _emit_committed(
    project_id: str, sha: str, *, author: str = "ai", diffs: list[FileDiff] | None = None
) -> None:
    payload: dict[str, Any] = {"type": "version_committed", "commit_sha": sha, "author": author}
    if diffs:
        payload["diffs"] = [asdict(d) for d in diffs]
    await emit_event(project_id, payload)


async def _emit_current_version(project_id: str, git: Git) -> None:
    head = await git.head_sha()
    await emit_transient(
        project_id, {"type": "version_preview_active", "commit_sha": head, "is_latest": not git.is_detached()}
    )


async def _emit_dirty_files(project_id: str, git: Git) -> None:
    await emit_transient(project_id, {"type": "workspace_dirty", "files": await git.changed_files()})


# -- Public API: the caller handles the errors these raise --


async def ensure_repo(project_id: str) -> None:
    async with _locked_workspace(project_id):
        pass


async def require_writable(project_id: str) -> None:
    async with _locked_workspace(project_id, [_not_busy, _not_detached]):
        pass


async def begin_turn(project_id: str) -> datetime | None:
    async with _locked_workspace(project_id, [_not_busy, _not_detached, _not_dirty]):
        return await try_claim_run(project_id)


def _edit_note(files: list[str]) -> str:
    return f"[I edited these files myself: {', '.join(files)}]" if files else "[I edited the project files myself]"


async def _commit_changes(
    project_id: str, git: Git, message: str, *, author: str, note: Callable[[list[str]], str] | None
) -> tuple[str, int, list[FileDiff]] | None:
    number = await count_versions(project_id)
    sha = await git.commit_all(_commit_message(number, message))
    if not sha:
        return None
    diffs = await git.commit_diffs(sha, max_chars=_MAX_DIFF_CHARS)
    if note:
        await save_message(project_id, ChatRole.user, note([d.path for d in diffs]))
    await _emit_committed(project_id, sha, author=author, diffs=diffs)
    return sha, number, diffs


async def save_version(project_id: str, *, message: str = _USER_EDITS_MESSAGE, author: str = "user") -> None:
    async with _locked_workspace(project_id, [_not_busy, _not_detached]) as git:
        note = _edit_note if author == "user" else None
        committed = await _commit_changes(project_id, git, message, author=author, note=note)
        if committed and author == "user":
            sha, number, diffs = committed
            log_bi_event("manual_edits_committed", version_id=sha, version_number=number, file_count=len(diffs))
        await _emit_dirty_files(project_id, git)


async def commit_user_change(
    project_id: str, *, message: str, note: str, change: Callable[[], Awaitable[None]]
) -> None:
    """Applies and commits one change. Needs a clean workspace, so no unsaved edits end up in the version."""
    async with _locked_workspace(project_id, [_not_busy, _not_detached, _not_dirty]) as git:
        await change()
        await _commit_changes(project_id, git, message, author="user", note=lambda _: note)
        await _emit_dirty_files(project_id, git)


async def discard_edits(project_id: str) -> None:
    async with _locked_workspace(project_id, [_not_busy, _not_detached]) as git:
        file_count = len(await git.changed_files())
        await git.discard_all()
        log_bi_event("manual_edits_discarded", file_count=file_count)
        await emit_transient(project_id, {"type": "workspace_reset"})
        await _emit_dirty_files(project_id, git)


async def preview_version(project_id: str, commit_sha: str) -> None:
    async with _locked_workspace(project_id, [_not_busy, _not_dirty]) as git:
        versions = await get_versions(project_id)
        if _find(versions, commit_sha) is None:
            raise UnknownVersionError(commit_sha)  # never hand raw client input to git
        number = _version_number(versions, commit_sha)
        log_bi_event(
            "version_previewed",
            version_id=commit_sha,
            version_number=number,
            versions_behind=len(versions) - 1 - number,
        )
        if commit_sha == _newest_sha(versions):
            await git.checkout_latest()  # viewing the newest version is the same as not previewing at all
        else:
            await git.checkout(commit_sha)
        await _emit_current_version(project_id, git)
        await _emit_dirty_files(project_id, git)


async def exit_preview(project_id: str) -> None:
    async with _locked_workspace(project_id) as git:
        await git.checkout_latest()
        await _emit_current_version(project_id, git)
        await _emit_dirty_files(project_id, git)


async def restore_version(project_id: str, commit_sha: str) -> None:
    async with _locked_workspace(project_id, [_not_busy, _not_dirty]) as git:
        versions = await get_versions(project_id)
        target = _find(versions, commit_sha)
        if target is None or target.id is None:
            raise UnknownVersionError(commit_sha)
        number = _version_number(versions, commit_sha)
        await git.restore_main(commit_sha)
        log_bi_event(
            "version_restored",
            version_id=commit_sha,
            version_number=number,
            versions_discarded=len(versions) - 1 - number,
        )
        await trim_events_after(project_id, target.id)
        await trim_messages_after(project_id, target.payload["_ts"])
        await emit_transient(project_id, {"type": "version_restored", "commit_sha": commit_sha})
        await _emit_dirty_files(project_id, git)


async def discard_agent_response(project_id: str, after_event_id: int, after_ts: str) -> None:
    async with _locked_workspace(project_id, [_not_detached]) as git:
        await git.discard_all()
        await trim_events_after(project_id, after_event_id)
        await trim_messages_after(project_id, after_ts)
        await emit_transient(project_id, {"type": "workspace_reset"})
        await _emit_dirty_files(project_id, git)


async def handle_action(project_id: str, msg_type: str, data: dict[str, Any]) -> None:
    match msg_type:
        case "preview_version":
            await preview_version(project_id, data.get("commit_sha", ""))
        case "restore_version":
            await restore_version(project_id, data.get("commit_sha", ""))
        case "exit_preview":
            await exit_preview(project_id)
        case "save_version":
            await save_version(project_id)
        case "discard_edits":
            await discard_edits(project_id)


# -- Public API: called from paths that must survive a versioning failure, so these swallow and log --


async def commit_turn(project_id: str) -> str | None:
    try:
        async with _locked_workspace(project_id) as git:
            if git.is_detached():
                logger.warning("[versioning] refusing to commit while detached for %s", project_id)
                return None
            sha = await git.commit_all(_commit_message(await count_versions(project_id), _TURN_MESSAGE))
            if sha:
                await _emit_committed(project_id, sha)
            await _emit_dirty_files(project_id, git)
            return sha
    except Exception:
        logger.exception("[versioning] commit_turn failed for %s", project_id)
        return None


async def broadcast_dirty(project_id: str) -> None:
    try:
        async with _locked_workspace(project_id) as git:
            await _emit_dirty_files(project_id, git)
    except Exception:
        logger.exception("[versioning] dirty broadcast failed for %s", project_id)


async def broadcast_current_version(project_id: str) -> None:
    try:
        async with _locked_workspace(project_id) as git:
            await _emit_current_version(project_id, git)
            await _emit_dirty_files(project_id, git)
    except Exception:
        logger.exception("[versioning] version broadcast failed for %s", project_id)
