"""End-to-end routing against the real DB: the message after a crashed "Accept plan" must not re-plan the app.

Execute stores `plan_accepted` before doing any work, but `action_complete` only at the end of a successful build.
Before the fix, routing looked only at `action_complete`, so after a crash the project still counted as new and the
next message went to PlanAgent, which planned the whole app again on top of the files the crashed run already wrote.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from flow44.ai.agents import routing
from flow44.ai.agents.followup.agent import FollowUpAgent
from flow44.ai.agents.plan.agent import PlanAgent
from flow44.ai.agents.routing import AgentRouter
from flow44.db.events import emit_event
from flow44.db.project import create_project

# The events a real Accept leaves behind when execute crashes after writing a file.
CRASHED_ACCEPT: list[dict[str, Any]] = [
    {"type": "plan_overview", "overview": {"summary": "Todo app"}},
    {"type": "plan_accepted", "overview": {"summary": "Todo app"}},
    {"type": "phase", "phase": "executing"},
    {"type": "task_update", "taskId": "t1", "status": "running", "file": "src/App.tsx"},
    {"type": "phase", "phase": "idle"},
    {"type": "error", "message": "AI processing failed"},
]


@pytest.fixture
def agents(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    plan_run = AsyncMock()
    followup_run = AsyncMock()
    interview_cls = MagicMock(return_value=MagicMock(ask=AsyncMock()))
    monkeypatch.setattr(PlanAgent, "__init__", lambda self, *a, **kw: None)
    monkeypatch.setattr(FollowUpAgent, "__init__", lambda self, *a, **kw: None)
    monkeypatch.setattr(PlanAgent, "run", plan_run)
    monkeypatch.setattr(FollowUpAgent, "run", followup_run)
    monkeypatch.setattr(routing, "InterviewAgent", interview_cls)
    return SimpleNamespace(plan_run=plan_run, followup_run=followup_run, interview_cls=interview_cls)


async def _project_with(events: list[dict[str, Any]]) -> str:
    project = await create_project("App", user_id="test-user")
    for event in events:
        await emit_event(project.id, dict(event), notify=False)
    return project.id


async def _send(project_id: str, *, interview: bool) -> None:
    router = AgentRouter(project_id, MagicMock(project_id=project_id), user_id="u", data_source_authorization=None)
    await router.handle_message("try again", [], model=None, interview=interview)


@pytest.mark.parametrize("interview", [False, True], ids=["build-mode", "interview-mode"])
async def test_message_after_crashed_accept_goes_to_followup(
    test_db: Any, agents: SimpleNamespace, interview: bool
) -> None:
    project_id = await _project_with(CRASHED_ACCEPT)

    await _send(project_id, interview=interview)

    agents.followup_run.assert_awaited_once_with("try again", [])
    agents.plan_run.assert_not_awaited()
    agents.interview_cls.assert_not_called()


async def test_brand_new_project_still_goes_to_plan(test_db: Any, agents: SimpleNamespace) -> None:
    project_id = await _project_with([])

    await _send(project_id, interview=False)

    agents.plan_run.assert_awaited_once_with("try again", [])
    agents.followup_run.assert_not_awaited()


async def test_plan_shown_but_not_accepted_still_goes_to_plan(test_db: Any, agents: SimpleNamespace) -> None:
    project_id = await _project_with([{"type": "plan_overview", "overview": {"summary": "Todo app"}}])

    await _send(project_id, interview=False)

    agents.plan_run.assert_awaited_once_with("try again", [])
    agents.followup_run.assert_not_awaited()


async def test_finished_build_goes_to_followup(test_db: Any, agents: SimpleNamespace) -> None:
    project_id = await _project_with([*CRASHED_ACCEPT[:2], {"type": "action_complete"}])

    await _send(project_id, interview=False)

    agents.followup_run.assert_awaited_once_with("try again", [])
    agents.plan_run.assert_not_awaited()
