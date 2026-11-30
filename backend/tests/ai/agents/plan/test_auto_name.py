from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from flow44.ai.agents.plan import agent as plan_agent_module
from flow44.ai.agents.plan.agent import PlanAgent, _clean_project_name
from flow44.ai.agents.plan.models import UserPlanOverview
from flow44.db.project import create_project, get_project


@pytest.fixture
def sandbox_for():
    return lambda project_id: SimpleNamespace(project_id=project_id)


def _agent(project_id: str, sandbox: SimpleNamespace) -> PlanAgent:
    agent = PlanAgent(project_id=project_id, sandbox=sandbox, user_id="user-1")  # type: ignore[arg-type]
    agent.emit = AsyncMock()  # type: ignore[method-assign]
    return agent


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('"Recipe Organizer"', "Recipe Organizer"),
        ("  Todo   App.  ", "Todo App"),
        ("“Budget Tracker”!", "Budget Tracker"),
        ("", ""),
        ("...", ""),
        ("x" * 100, "x" * 40),
    ],
)
def test_clean_project_name(raw: str, expected: str) -> None:
    assert _clean_project_name(raw) == expected


async def test_untitled_project_is_renamed_and_event_emitted(test_db, sandbox_for) -> None:
    project = await create_project("Untitled", user_id="user-1")
    agent = _agent(project.id, sandbox_for(project.id))

    await agent._apply_suggested_name('"Recipe Organizer"')

    assert (await get_project(project.id)).name == "Recipe Organizer"  # type: ignore[union-attr]
    agent.emit.assert_awaited_once_with({"type": "project_renamed", "name": "Recipe Organizer"})  # type: ignore[attr-defined]


async def test_hebrew_default_name_counts_as_untitled(test_db, sandbox_for) -> None:
    project = await create_project("ללא שם", user_id="user-1")
    agent = _agent(project.id, sandbox_for(project.id))

    await agent._apply_suggested_name("מנהל משימות")

    assert (await get_project(project.id)).name == "מנהל משימות"  # type: ignore[union-attr]


async def test_custom_name_is_never_overwritten(test_db, sandbox_for) -> None:
    project = await create_project("My Own Name", user_id="user-1")
    agent = _agent(project.id, sandbox_for(project.id))

    await agent._apply_suggested_name("Something Else")

    assert (await get_project(project.id)).name == "My Own Name"  # type: ignore[union-attr]
    agent.emit.assert_not_awaited()  # type: ignore[attr-defined]


async def test_empty_suggestion_leaves_name_unchanged(test_db, sandbox_for) -> None:
    project = await create_project("Untitled", user_id="user-1")
    agent = _agent(project.id, sandbox_for(project.id))

    await agent._apply_suggested_name("  ...  ")

    assert (await get_project(project.id)).name == "Untitled"  # type: ignore[union-attr]
    agent.emit.assert_not_awaited()  # type: ignore[attr-defined]


async def test_naming_failure_never_breaks_the_plan(test_db, sandbox_for, monkeypatch: pytest.MonkeyPatch) -> None:
    project = await create_project("Untitled", user_id="user-1")
    agent = _agent(project.id, sandbox_for(project.id))
    monkeypatch.setattr(plan_agent_module, "rename_project", AsyncMock(side_effect=RuntimeError("db down")))

    await agent._apply_suggested_name("Recipe Organizer")  # must not raise

    agent.emit.assert_not_awaited()  # type: ignore[attr-defined]


async def _overview_prompt_and_result(
    agent: PlanAgent, monkeypatch: pytest.MonkeyPatch
) -> tuple[str, UserPlanOverview]:
    complete = AsyncMock(return_value=json.dumps({"name": "Recipe Organizer", "summary": "s"}))
    monkeypatch.setattr(plan_agent_module, "complete_chat", complete)
    agent._state.user_content = "a recipe app"
    overview = await agent._build_user_plan_overview()
    return complete.await_args.args[1], overview


async def test_prompt_requests_a_name_only_for_untitled_projects(
    test_db, sandbox_for, monkeypatch: pytest.MonkeyPatch
) -> None:
    untitled = await create_project("Untitled", user_id="user-1")
    named = await create_project("Custom", user_id="user-1")

    prompt, overview = await _overview_prompt_and_result(_agent(untitled.id, sandbox_for(untitled.id)), monkeypatch)
    assert '"name"' in prompt
    assert overview.name == "Recipe Organizer"

    prompt, _ = await _overview_prompt_and_result(_agent(named.id, sandbox_for(named.id)), monkeypatch)
    assert '"name"' not in prompt
