from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status

from flow44.ai.agents.execute.agent import ExecuteAgent
from flow44.ai.agents.fix_error.agent import FixErrorAgent
from flow44.ai.agents.interview.models import InterviewAnswer, InterviewSession
from flow44.ai.agents.plan.agent import PlanAgent
from flow44.ai.agents.routing import AgentRouter
from flow44.ai.attachments import MAX_ATTACHMENTS_PER_MESSAGE, unsupported_reason
from flow44.ai.core.provider import ContextWindowExceeded
from flow44.ai.selected_elements_context import format_selected_elements, parse_selected_elements
from flow44.ai.state import BuildState
from flow44.api.deps import Permission, ProjectDep, TokenDep, WsProjectDep, WsUserDep, require_ws_permission
from flow44.config import settings
from flow44.db.chat import ChatRole, count_user_messages, get_messages, save_message
from flow44.db.events import emit_event, emit_transient, get_events, get_last_event_id, subscribe, unsubscribe
from flow44.db.heartbeat import clear_heartbeat, touch_heartbeat
from flow44.db.paused_turn import clear_paused_turn, get_paused_turn, pause_turn
from flow44.db.uploads import Upload, get_uploads
from flow44.feature_flags import FeatureFlag, is_feature_enabled
from flow44.logic import data_source as ds_logic
from flow44.sandbox.manager import sandbox_manager
from flow44.services import run_abort
from flow44.services.logging import log_bi_event
from flow44.services.versioning import service as versioning
from flow44.services.versioning.git import GitError
from flow44.workspace_gate import are_workspaces_disabled

logger = logging.getLogger(__name__)

http_router = APIRouter(prefix="/api/chat", tags=["chat"])
ws_router = APIRouter()


# Strong refs: asyncio holds tasks weakly, so a run could be GC'd mid-flight.
_RUNNING: set[asyncio.Task[None]] = set()

_AGENT_BUSY = {"type": "error", "message": "An agent is already running for this project"}
_VERSION_FAILED = {"type": "version_error", "message": "Version operation failed", "code": "failed"}


def _message_too_long(text: str | None) -> dict[str, Any] | None:
    limit = settings.CHAT_MESSAGE_MAX_CHARS
    if text is None or len(text) <= limit:
        return None
    return {"type": "error", "message": f"Message is too long ({len(text):,} characters, max {limit:,})"}


class AgentAlreadyRunning(Exception):
    pass


class AttachmentsRejected(Exception):
    pass


class _RunBudgetExceeded(Exception):
    """The run outlived AGENT_RUN_TIMEOUT (distinct from a TimeoutError the agent raises)."""


class _RunAborted(Exception):
    """The user asked to stop the run."""


@dataclass
class _Beat:
    """The heartbeat timestamp this run currently owns — its lock token."""

    at: datetime


@dataclass
class _UserTurn:
    prompt: str
    event: dict[str, Any]
    context: str = ""
    attachment_ids: list[str] = field(default_factory=list)

    @property
    def model_content(self) -> str:
        return f"{self.prompt}\n\n{self.context}" if self.context else self.prompt


async def _heartbeat_until_done(project_id: str, run_task: asyncio.Task[Any], beat: _Beat) -> None:
    deadline = time.monotonic() + settings.AGENT_RUN_TIMEOUT
    beat_interval = settings.AGENT_RUN_STALE_TIMEOUT / 4
    with run_abort.watch(project_id) as abort_requested:
        abort_wait = asyncio.create_task(abort_requested.wait())
        try:
            while time.monotonic() < deadline:
                timeout = min(beat_interval, deadline - time.monotonic())
                done, _ = await asyncio.wait(
                    {run_task, abort_wait}, timeout=timeout, return_when=asyncio.FIRST_COMPLETED
                )
                if run_task in done:
                    return
                if abort_wait in done:
                    raise _RunAborted
                try:
                    beat.at = await touch_heartbeat(project_id)
                except Exception:
                    # A transient DB blip must not tear down a healthy run; the reaper covers a
                    # genuinely dead one if writes keep failing past the stale window.
                    logger.warning(
                        "[chat] Heartbeat write failed for session %s; continuing", project_id, exc_info=True
                    )
            raise _RunBudgetExceeded
        finally:
            await _cancel_task(abort_wait)


async def _cancel_task(task: asyncio.Task[Any]) -> None:
    if task.done():
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


async def _report_run_failure(project_id: str, message: str) -> None:
    await emit_event(project_id, {"type": "phase", "phase": "idle"})
    await emit_event(project_id, {"type": "error", "message": message})


Rollback = Callable[[], Awaitable[None]]


async def _rollback_turn(
    project_id: str, after_event_id: int, after_ts: str, on_abort: Callable[[], Awaitable[Any]] | None
) -> None:
    await versioning.discard_agent_response(project_id, after_event_id, after_ts)
    if on_abort is not None:
        await on_abort()


async def _run_agent_safe(project_id: str, coro: Any, claimed_at: datetime, rollback: Rollback | None = None) -> None:
    """Run the agent under a heartbeat + timeout, surfacing failures to the client."""
    run_task = asyncio.create_task(coro)
    beat = _Beat(at=claimed_at)
    aborted = False
    try:
        await _heartbeat_until_done(project_id, run_task, beat)
        await run_task
    except _RunAborted:
        logger.info("[chat] Run aborted by the user for session %s", project_id)
        aborted = True
    except _RunBudgetExceeded:
        logger.error(
            "[chat] Background agent timed out after %ss for session %s", settings.AGENT_RUN_TIMEOUT, project_id
        )
        # Stop the agent before reporting idle, so a late event can't re-stick the UI.
        await _cancel_task(run_task)
        await _report_run_failure(project_id, "AI processing timed out")
    except ContextWindowExceeded:
        logger.error("[chat] Context window exceeded for session %s", project_id)
        await _report_run_failure(
            project_id, "This request grew too large for the model. Try a smaller, more focused request."
        )
    except Exception:
        logger.exception("[chat] Background agent failed for session %s", project_id)
        await _report_run_failure(project_id, "AI processing failed")
    finally:
        await _cancel_task(run_task)
        if aborted:
            try:
                if rollback is not None:
                    await rollback()
            except Exception:
                logger.exception("[chat] Rolling back the aborted turn failed for session %s", project_id)
        else:
            await versioning.commit_turn(project_id)
        await clear_heartbeat(project_id, only_beat=beat.at)
        await emit_transient(project_id, {"type": "turn_aborted" if aborted else "run_released"})


async def _claim_run(project_id: str) -> datetime:
    claimed_at = await versioning.begin_turn(project_id)
    if claimed_at is None:
        raise AgentAlreadyRunning
    return claimed_at


def _start_agent(project_id: str, coro: Any, claimed_at: datetime, rollback: Rollback | None = None) -> None:
    task = asyncio.create_task(_run_agent_safe(project_id, coro, claimed_at, rollback))
    _RUNNING.add(task)
    task.add_done_callback(_RUNNING.discard)


async def _start_turn(
    project_id: str,
    make_coro: Callable[[], Any],
    prepare: Callable[[], Awaitable[Any]] | None = None,
    on_abort: Callable[[], Awaitable[Any]] | None = None,
) -> None:
    claimed_at = await _claim_run(project_id)
    try:
        if prepare is not None:
            await prepare()
        rollback = partial(
            _rollback_turn, project_id, await get_last_event_id(project_id), datetime.now(UTC).isoformat(), on_abort
        )
        _start_agent(project_id, make_coro(), claimed_at, rollback)
    except Exception:
        await clear_heartbeat(project_id, only_beat=claimed_at)
        raise


async def _save_user_turn(project_id: str, turn: _UserTurn) -> None:
    await save_message(project_id, ChatRole.user, turn.model_content, attachment_ids=turn.attachment_ids or None)
    log_bi_event(
        "prompt_submitted",
        prompt_length=len(turn.prompt),
        prompt_sequence_number=await count_user_messages(project_id),
        selected_element_count=len(turn.event.get("selected_elements", [])),
        attachment_count=len(turn.attachment_ids),
        data_source_count=len(turn.event.get("data_sources", [])),
    )
    await emit_event(project_id, turn.event, notify=False)


async def _resolve_attachments(project_id: str, raw_ids: Any, model: str | None) -> list[Upload]:
    if not raw_ids:
        return []
    if not isinstance(raw_ids, list) or not all(isinstance(i, str) for i in raw_ids):
        raise AttachmentsRejected("Invalid attachments.")
    if len(raw_ids) > MAX_ATTACHMENTS_PER_MESSAGE:
        raise AttachmentsRejected(f"Attach at most {MAX_ATTACHMENTS_PER_MESSAGE} files per message.")
    uploads = await get_uploads(project_id, raw_ids)
    if len(uploads) != len(raw_ids):
        raise AttachmentsRejected("An attachment couldn't be found. Remove it and try again.")
    if reason := unsupported_reason(uploads, model):
        raise AttachmentsRejected(reason)
    return uploads


@http_router.get("/{project_id}/history")
async def chat_history(project: ProjectDep) -> list[dict[str, Any]]:
    messages = await get_messages(project.id)
    return [m.model_dump() for m in messages]


@http_router.get("/{project_id}/events")
async def chat_events(project: ProjectDep) -> list[dict[str, Any]]:
    events = await get_events(project.id)
    return [{**evt.payload, "_ts": evt.created_at} for evt in events]


@ws_router.websocket("/ws/chat/{project_id}")
async def chat_ws(  # noqa: C901, PLR0915
    websocket: WebSocket,
    project: WsProjectDep,
    user_id: WsUserDep,
    data_source_authorization: TokenDep = None,
    _perms: set[Permission] = require_ws_permission(Permission.write),
) -> None:
    await websocket.accept()
    logger.info("[chat] WebSocket accepted for session %s", project.id)

    try:
        sandbox = await sandbox_manager.wake_sandbox(project.id)
    except Exception:
        logger.exception("[chat] Failed to prepare sandbox for session %s", project.id)
        await websocket.send_json({"type": "error", "message": "Failed to prepare project sandbox"})
        await websocket.close()
        return

    queue = subscribe(project.id)
    await versioning.broadcast_current_version(project.id)

    async def _forward_events() -> None:
        try:
            while True:
                event = await queue.get()
                await websocket.send_json(event)
        except Exception:
            logger.debug("Event forwarding stopped for session %s", project.id)

    async def _paused_state(phase: str, missing: str) -> str | None:
        turn = await get_paused_turn(project.id)
        if turn is None or turn.phase != phase:
            await websocket.send_json({"type": "error", "message": missing})
            return None
        return turn.state_json

    router = AgentRouter(project.id, sandbox, user_id=user_id, data_source_authorization=data_source_authorization)
    can_choose_model = await is_feature_enabled(user_id, FeatureFlag.model_selector)

    async def _receive_actions() -> None:  # noqa: C901, PLR0912, PLR0915
        while True:
            raw = await websocket.receive_text()
            if await are_workspaces_disabled(user_id):
                await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Workspaces are disabled")
                return
            data = json.loads(raw)
            msg_type = data.get("type")
            selected_model: str | None = data.get("model") if can_choose_model else None

            try:
                if msg_type == "message":
                    user_content: str = data["content"]
                    if error := _message_too_long(user_content):
                        await websocket.send_json(error)
                        continue
                    ds_ids: list[int] = data.get("dataSourceIds") or []
                    mode: str = data.get("mode", "build")
                    elements = parse_selected_elements(data.get("selectedElements"))
                    attachments = await _resolve_attachments(project.id, data.get("attachmentIds"), selected_model)

                    user_event: dict[str, Any] = {"type": "user_message", "content": user_content}
                    turn = _UserTurn(prompt=user_content, event=user_event)
                    if elements:
                        user_event["selected_elements"] = [el.model_dump() for el in elements]
                        turn.context = format_selected_elements(elements)
                    if attachments:
                        user_event["attachments"] = [
                            u.model_dump(include={"id", "name", "content_type", "width", "height"}) for u in attachments
                        ]
                        turn.attachment_ids = [u.id for u in attachments]
                    if ds_ids:
                        ds_names: list[str] = []
                        for ds_id in ds_ids:
                            name = await ds_logic.get_display_name(
                                ds_id,
                                authorization=data_source_authorization,
                            )
                            ds_names.append(name)
                        user_event["data_sources"] = [
                            {"id": dsid, "name": dsname} for dsid, dsname in zip(ds_ids, ds_names, strict=True)
                        ]

                    source_ids = [str(dsid) for dsid in ds_ids] if ds_ids else None
                    # Claim first: a refused turn must not leave the message behind.
                    await _start_turn(
                        project.id,
                        partial(
                            router.handle_message,
                            turn.model_content,
                            source_ids,
                            model=selected_model,
                            interview=mode == "interview",
                            attachment_ids=turn.attachment_ids,
                        ),
                        prepare=partial(_save_user_turn, project.id, turn),
                    )

                elif msg_type == "plan_response":
                    action = data.get("action")
                    feedback = data.get("feedback")
                    if error := _message_too_long(feedback):
                        await websocket.send_json(error)
                        continue

                    state_json = await _paused_state("awaiting_approval", "No pending plan found")
                    if state_json is None:
                        continue
                    state = BuildState.model_validate_json(state_json)

                    if action == "accept":
                        execute_model = selected_model or state.model
                        # Potentially refuse the plan if it's accepted with a different model than the one that made it.
                        await _resolve_attachments(project.id, state.attachment_ids, execute_model)
                        execute_agent = ExecuteAgent(
                            project_id=project.id,
                            sandbox=sandbox,
                            state=state,
                            model=execute_model,
                            user_id=user_id,
                        )
                        # before the delete: a refusal must not lose the plan
                        await _start_turn(
                            project.id,
                            execute_agent.run,
                            prepare=partial(clear_paused_turn, project.id),
                            on_abort=partial(pause_turn, project.id, "awaiting_approval", state_json),
                        )

                    elif action == "modify" and feedback:
                        plan_agent = PlanAgent(
                            project_id=project.id,
                            sandbox=sandbox,
                            model=selected_model or state.model,
                            user_id=user_id,
                        )
                        await _start_turn(project.id, partial(plan_agent.rebuild_with_feedback, state, feedback))

                elif msg_type == "interview_response":
                    action = data.get("action")
                    if action not in ("submit", "skip"):
                        await websocket.send_json({"type": "error", "message": "Invalid interview action"})
                        continue

                    state_json = await _paused_state("awaiting_interview", "No pending interview found")
                    if state_json is None:
                        continue
                    session = InterviewSession.model_validate_json(state_json)

                    answers: list[InterviewAnswer] = []
                    if action == "submit":
                        answers = [InterviewAnswer.model_validate(a) for a in data.get("answers") or []]

                    await _start_turn(
                        project.id,
                        partial(router.resume_interview, session, answers, model=session.model),
                        prepare=partial(clear_paused_turn, project.id),
                        on_abort=partial(pause_turn, project.id, "awaiting_interview", state_json),
                    )

                elif msg_type == "fix_error":
                    error_message = data.get("error_message", "")
                    error_file = data.get("error_file")
                    error_line = data.get("error_line")
                    error_stack = data.get("error_stack")

                    error_desc = f"Fix error: {error_message}"
                    if error_file:
                        error_desc += f" in {error_file}"
                    fix_event: dict[str, Any] = {
                        "type": "user_message",
                        "content": "",
                        "error_fix_request": {
                            "errorMessage": error_message,
                            "errorFile": error_file,
                            "errorLine": error_line,
                            "errorStack": error_stack,
                        },
                    }
                    fix_agent = FixErrorAgent(
                        project_id=project.id,
                        sandbox=sandbox,
                        model=selected_model,
                        user_id=user_id,
                    )
                    await _start_turn(
                        project.id,
                        partial(
                            fix_agent.run,
                            error_message=error_message,
                            error_file=error_file,
                            error_line=error_line,
                            error_stack=error_stack,
                        ),
                        prepare=partial(_save_user_turn, project.id, _UserTurn(prompt=error_desc, event=fix_event)),
                    )

                elif msg_type == "abort":
                    await run_abort.request_abort(project.id)

                else:
                    await versioning.handle_action(project.id, msg_type, data)
            except AgentAlreadyRunning:
                await websocket.send_json(_AGENT_BUSY)
            except AttachmentsRejected as exc:
                await websocket.send_json({"type": "error", "message": str(exc)})
            except versioning.WorkspaceLocked as exc:
                await websocket.send_json(exc.payload)
            except (GitError, versioning.UnknownVersionError):
                logger.exception("[versioning] %s failed for %s", msg_type, project.id)
                await websocket.send_json(_VERSION_FAILED)

    forward_task = asyncio.create_task(_forward_events())

    try:
        await _receive_actions()
    except WebSocketDisconnect:
        logger.info("[chat] WebSocket disconnected for session %s", project.id)
    except Exception:
        logger.exception("[chat] Unhandled error in chat WebSocket for session %s", project.id)
        try:
            await websocket.send_json({"type": "error", "message": "Internal server error"})
        except Exception:  # noqa: S110 — WS may already be closed
            pass
    finally:
        await _cancel_task(forward_task)
        unsubscribe(project.id, queue)
