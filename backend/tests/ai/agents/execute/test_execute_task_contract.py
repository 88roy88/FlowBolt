"""Tests for ExecuteAgent._execute_task contract enforcement."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

import pytest

from flow44.ai.agents.execute import agent as execute_agent
from flow44.ai.agents.execute.agent import ExecuteAgent, format_build_status
from flow44.ai.agents.execute.execution_state import ExecutionState
from flow44.ai.agents.execute.models import Task, WorkPlan
from flow44.ai.agents.plan.models import (
    ArchitectureDesign,
    PlanDecision,
    PlanFeature,
    UserPlanOverview,
    UXDesign,
)
from flow44.ai.file_safety import FileSafetyError
from flow44.ai.state import BuildState
from flow44.db.chat import ChatRole

_ARTIFACT = """<flowArtifact id="a" title="t">
<flowAction type="file" filePath="src/components/Foo.tsx">
FOO
</flowAction>
<flowAction type="file" filePath="src/components/Bar.tsx">
BAR
</flowAction>
</flowArtifact>"""


class _RecordingSandbox:
    def __init__(self) -> None:
        self.written: list[tuple[str, str]] = []

    async def write_file(self, path: str, content: str) -> None:
        self.written.append((path, content))


async def _noop_emit(_event: dict[str, Any]) -> None:
    return None


def _make_state(task: Task, sandbox: _RecordingSandbox) -> ExecutionState:
    build_state = BuildState(project_id="p")
    build_state.work_plan = WorkPlan(
        id="w",
        summary="",
        architecture=ArchitectureDesign(),
        ux_design=UXDesign(),
        tasks=[task],
    )
    return ExecutionState(
        build_state=build_state,
        project_id="p",
        sandbox_ref=sandbox,
        emit_fn=_noop_emit,
        llm_metadata_fn=lambda _name, **_kwargs: {},
    )


def _stream_artifact(artifact: str) -> Any:
    async def _fake_stream(*_args: Any, **_kwargs: Any) -> AsyncIterator[str]:
        yield artifact

    return _fake_stream


async def test_execute_task_drops_unexpected_file_but_writes_expected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(execute_agent, "stream_chat", _stream_artifact(_ARTIFACT))

    sandbox = _RecordingSandbox()
    task = Task(id="t1", title="A", description="", files=["src/components/Foo.tsx"])
    state = _make_state(task, sandbox)

    agent = ExecuteAgent.__new__(ExecuteAgent)
    await agent._execute_task(task, state)

    assert sandbox.written == [("src/components/Foo.tsx", "FOO")]
    assert state.build_state.completed_files == {"src/components/Foo.tsx": "FOO"}
    assert task.status == "completed"
    assert len(state.rejected_files) == 1
    assert str(state.rejected_files[0]) == "File is outside the task contract: src/components/Bar.tsx"


async def test_execute_task_records_note_for_unsafe_path(monkeypatch: pytest.MonkeyPatch) -> None:
    artifact = """<flowArtifact id="a" title="t">
<flowAction type="file" filePath="/etc/nowhere/Foo.tsx">
FOO
</flowAction>
</flowArtifact>"""
    monkeypatch.setattr(execute_agent, "stream_chat", _stream_artifact(artifact))

    sandbox = _RecordingSandbox()
    task = Task(id="t1", title="A", description="", files=["src/components/Foo.tsx"])
    state = _make_state(task, sandbox)

    agent = ExecuteAgent.__new__(ExecuteAgent)
    await agent._execute_task(task, state)

    assert sandbox.written == []
    assert task.status == "completed"
    assert len(state.rejected_files) == 1
    assert "/etc/nowhere/Foo.tsx" in str(state.rejected_files[0])


async def test_step_fix_errors_delivers_rejection_notes_as_message(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[list[Any]] = []

    def _capturing_stream(messages: list[Any], *_args: Any, **_kwargs: Any) -> AsyncIterator[str]:
        captured.append(messages)

        async def _empty() -> AsyncIterator[str]:
            return
            yield

        return _empty()

    monkeypatch.setattr(execute_agent, "stream_chat", _capturing_stream)

    task = Task(id="t1", title="A", description="", files=["src/components/Foo.tsx"])
    state = _make_state(task, _RecordingSandbox())
    state.all_errors = "## TypeScript Errors\nboom"
    state.rejected_files = [FileSafetyError("something rejected")]

    agent = ExecuteAgent.__new__(ExecuteAgent)
    await agent._step_fix_errors(state)

    assert len(captured) == 1
    assert len(captured[0]) == 1
    message = captured[0][0].content
    assert "boom" in message
    assert "Changes that could not be applied" in message
    assert "rejected" in message
    assert len(state.rejected_files) == 1
    assert "something rejected" in str(state.rejected_files[0])


async def test_step_fix_errors_sends_single_message_without_notes(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[list[Any]] = []

    def _capturing_stream(messages: list[Any], *_args: Any, **_kwargs: Any) -> AsyncIterator[str]:
        captured.append(messages)

        async def _empty() -> AsyncIterator[str]:
            return
            yield

        return _empty()

    monkeypatch.setattr(execute_agent, "stream_chat", _capturing_stream)

    task = Task(id="t1", title="A", description="", files=["src/components/Foo.tsx"])
    state = _make_state(task, _RecordingSandbox())
    state.all_errors = "## TypeScript Errors\nboom"

    agent = ExecuteAgent.__new__(ExecuteAgent)
    await agent._step_fix_errors(state)

    assert len(captured) == 1
    assert len(captured[0]) == 1
    message = captured[0][0].content
    assert "## Build errors" in message
    assert "boom" in message
    assert "Changes that could not be applied" not in message


def test_route_after_validate_treats_rejections_like_errors() -> None:
    task = Task(id="t1", title="A", description="", files=["src/components/Foo.tsx"])
    state = _make_state(task, _RecordingSandbox())
    agent = ExecuteAgent.__new__(ExecuteAgent)

    assert agent._route_after_validate(state) == "summarize"

    state.rejected_files = [FileSafetyError("something rejected")]
    assert agent._route_after_validate(state) == "fix_errors"

    state.fix_attempts = 10
    assert agent._route_after_validate(state) == "summarize"


async def test_step_fix_errors_rejection_only_composes_single_message(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[list[Any]] = []

    def _capturing_stream(messages: list[Any], *_args: Any, **_kwargs: Any) -> AsyncIterator[str]:
        captured.append(messages)

        async def _empty() -> AsyncIterator[str]:
            return
            yield

        return _empty()

    monkeypatch.setattr(execute_agent, "stream_chat", _capturing_stream)

    task = Task(id="t1", title="A", description="", files=["src/components/Foo.tsx"])
    state = _make_state(task, _RecordingSandbox())
    state.rejected_files = [FileSafetyError("something rejected")]

    agent = ExecuteAgent.__new__(ExecuteAgent)
    await agent._step_fix_errors(state)

    assert len(captured) == 1
    assert len(captured[0]) == 1
    message = captured[0][0].content
    assert "## Build errors" not in message
    assert "Changes that could not be applied" in message
    assert "rejected" in message
    assert len(state.rejected_files) == 1
    assert "something rejected" in str(state.rejected_files[0])


async def test_step_fix_errors_retains_rejections_when_stream_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    def _raising_stream(*_args: Any, **_kwargs: Any) -> AsyncIterator[str]:
        async def _boom() -> AsyncIterator[str]:
            raise RuntimeError("stream exploded")
            yield

        return _boom()

    monkeypatch.setattr(execute_agent, "stream_chat", _raising_stream)

    task = Task(id="t1", title="A", description="", files=["src/components/Foo.tsx"])
    state = _make_state(task, _RecordingSandbox())
    state.rejected_files = [FileSafetyError("something rejected")]

    agent = ExecuteAgent.__new__(ExecuteAgent)
    await agent._step_fix_errors(state)

    assert len(state.rejected_files) == 1
    assert "rejected" in str(state.rejected_files[0])


async def test_step_summarize_emits_error_for_unresolved_rejections(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _fake_complete_chat(*_args: Any, **_kwargs: Any) -> str:
        return "{}"

    monkeypatch.setattr(execute_agent, "complete_chat", _fake_complete_chat)

    events: list[dict[str, Any]] = []

    async def _recording_emit(event: dict[str, Any]) -> None:
        events.append(event)

    task = Task(id="t1", title="A", description="", files=["src/components/Foo.tsx"])
    state = _make_state(task, _RecordingSandbox())
    state.emit_fn = _recording_emit
    state.rejected_files = [FileSafetyError("something rejected")]

    agent = ExecuteAgent.__new__(ExecuteAgent)
    await agent._step_summarize(state)

    error_events = [e for e in events if e["type"] == "error"]
    assert len(error_events) == 1
    assert "rejected" in error_events[0]["message"]


async def test_step_summarize_drops_files_not_actually_written(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _fake_complete_chat(*_args: Any, **_kwargs: Any) -> str:
        return json.dumps(
            {
                "summary": "s",
                "tech_stack": ["React"],
                "features": ["f"],
                "file_overview": {"src/App.tsx": "written", "src/main.tsx": "phantom"},
            }
        )

    async def _noop_update(*_args: Any, **_kwargs: Any) -> None:
        return None

    monkeypatch.setattr(execute_agent, "complete_chat", _fake_complete_chat)
    monkeypatch.setattr(execute_agent, "update_project_summary", _noop_update)

    events: list[dict[str, Any]] = []

    async def _recording_emit(event: dict[str, Any]) -> None:
        events.append(event)

    task = Task(id="t1", title="A", description="", files=["src/App.tsx"])
    state = _make_state(task, _RecordingSandbox())
    state.emit_fn = _recording_emit
    state.build_state.completed_files = {"src/App.tsx": "x"}

    agent = ExecuteAgent.__new__(ExecuteAgent)
    await agent._step_summarize(state)

    summary_events = [e for e in events if e["type"] == "project_summary"]
    assert len(summary_events) == 1
    assert state.summary_written
    file_overview = summary_events[0]["summary"]["file_overview"]
    assert "src/App.tsx" in file_overview
    assert "src/main.tsx" not in file_overview


def _approved_plan(tasks: list[Task] | None) -> BuildState:
    build_state = BuildState(project_id="p")
    build_state.user_plan_overview = UserPlanOverview(
        summary="A task manager.",
        features=[PlanFeature(title="Task list", description="filter by project")],
        decisions=[PlanDecision(id="d1", title="Storage", chosen="Local storage", alternatives=["Server"])],
    )
    if tasks is not None:
        build_state.work_plan = WorkPlan(
            id="w", summary="", architecture=ArchitectureDesign(), ux_design=UXDesign(), tasks=tasks
        )
    return build_state


def _agent_whose_build_ends(
    build_state: BuildState, outcome: BaseException | None, *, summary_written: bool = True
) -> ExecuteAgent:
    async def _flow_run(state: ExecutionState, **_kwargs: Any) -> ExecutionState:
        if outcome is not None:
            raise outcome
        state.summary_written = summary_written
        return state

    async def _noop(*_args: Any, **_kwargs: Any) -> None:
        return None

    agent = ExecuteAgent.__new__(ExecuteAgent)
    agent.project_id = "p"
    agent.sandbox = _RecordingSandbox()
    agent.model = None
    agent._trace_id = None
    agent._build_state = build_state
    agent._flow = type("_Flow", (), {"run": staticmethod(_flow_run)})()
    agent._setup_trace = lambda tags: None
    agent._set_trace_input = lambda input_data: None
    agent._set_trace_output = lambda output: None
    agent.emit = _noop
    return agent


def _record_saved_messages(monkeypatch: pytest.MonkeyPatch) -> list[tuple[ChatRole, str]]:
    saved: list[tuple[ChatRole, str]] = []

    async def _save(_project_id: str, role: ChatRole, content: str, **_kwargs: Any) -> None:
        saved.append((role, content))

    monkeypatch.setattr(execute_agent, "save_message", _save)
    return saved


def test_build_status_lists_the_approved_plan_and_the_tasks_done_and_not_built() -> None:
    tasks = [
        Task(id="t1", title="Layout", description="long task description", files=["src/App.tsx"], status="completed"),
        Task(id="t2", title="Task list page", description="", files=["src/List.tsx"], status="failed"),
        Task(id="t3", title="Calendar", description="", files=["src/Calendar.tsx"]),
    ]

    status = format_build_status(_approved_plan(tasks))

    assert "the build stopped before it finished" in status
    assert "Plan: A task manager." in status
    assert "Features: Task list: filter by project" in status
    assert "Decisions: Storage: Local storage" in status
    assert "Done: Layout\n" in status
    assert "Not built: Task list page; Calendar" in status
    assert "Server" not in status
    assert "long task description" not in status


def test_build_status_before_the_task_list_says_the_build_did_not_start() -> None:
    status = format_build_status(_approved_plan(None))

    assert "Plan: A task manager." in status
    assert "The build did not start" in status
    assert "Done:" not in status


@pytest.mark.parametrize("crash", [RuntimeError("boom"), asyncio.CancelledError()])
async def test_crashed_build_saves_the_status_message_and_reraises(
    monkeypatch: pytest.MonkeyPatch, crash: BaseException
) -> None:
    saved = _record_saved_messages(monkeypatch)
    tasks = [Task(id="t1", title="Layout", description="", files=["src/App.tsx"], status="completed")]
    build_state = _approved_plan(tasks)

    with pytest.raises(type(crash)):
        await _agent_whose_build_ends(build_state, crash).run()

    assert saved == [(ChatRole.assistant, format_build_status(build_state))]


async def test_finished_build_saves_no_status_message(monkeypatch: pytest.MonkeyPatch) -> None:
    saved = _record_saved_messages(monkeypatch)
    tasks = [Task(id="t1", title="Layout", description="", files=["src/App.tsx"], status="completed")]

    await _agent_whose_build_ends(_approved_plan(tasks), None).run()

    assert saved == []


async def test_finished_build_with_a_failed_task_saves_what_was_not_built(monkeypatch: pytest.MonkeyPatch) -> None:
    saved = _record_saved_messages(monkeypatch)
    tasks = [
        Task(id="t1", title="Layout", description="", files=["src/App.tsx"], status="completed"),
        Task(id="t2", title="Calendar", description="", files=["src/Calendar.tsx"], status="failed"),
    ]

    await _agent_whose_build_ends(_approved_plan(tasks), None).run()

    assert len(saved) == 1
    role, status = saved[0]
    assert role == ChatRole.assistant
    assert status.startswith("I built the plan you approved, but some parts were not built.")
    assert "Done: Layout\n" in status
    assert "Not built: Calendar" in status


async def test_finished_build_without_a_summary_saves_the_status_without_a_not_built_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    saved = _record_saved_messages(monkeypatch)
    tasks = [Task(id="t1", title="Layout", description="", files=["src/App.tsx"], status="completed")]

    await _agent_whose_build_ends(_approved_plan(tasks), None, summary_written=False).run()

    assert len(saved) == 1
    status = saved[0][1]
    assert status.startswith("I built the plan you approved")
    assert "Done: Layout" in status
    assert "Not built" not in status


async def test_failed_status_save_keeps_the_build_error(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _failing_save(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("db down")

    monkeypatch.setattr(execute_agent, "save_message", _failing_save)

    with pytest.raises(RuntimeError, match="boom"):
        await _agent_whose_build_ends(_approved_plan(None), RuntimeError("boom")).run()
