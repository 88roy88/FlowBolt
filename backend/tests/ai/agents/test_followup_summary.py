from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from flow44.ai.agents.file_diffs import DiffTracker
from flow44.ai.agents.followup import agent as followup_module
from flow44.ai.agents.followup.agent import FollowUpAgent
from flow44.db.chat import ChatMessage, ChatRole


class _FakeSandbox:
    def __init__(self, files: dict[str, str]) -> None:
        self.files = files

    async def read_file(self, path: str) -> str:
        if path not in self.files:
            raise FileNotFoundError(path)
        return self.files[path]

    async def list_files(self) -> list[Any]:
        return []


def _make_agent(sandbox: _FakeSandbox) -> FollowUpAgent:
    agent = FollowUpAgent.__new__(FollowUpAgent)
    agent.project_id = "p1"
    agent.sandbox = sandbox  # type: ignore[assignment]
    agent.model = None
    agent._steps = []
    agent._executor = None  # type: ignore[assignment]
    agent._diffs = DiffTracker()
    return agent


def _stub_run_dependencies(monkeypatch: pytest.MonkeyPatch, agent: FollowUpAgent) -> AsyncMock:
    update = AsyncMock()
    react_flow = AsyncMock()
    react_flow.react_loop.return_value = "done"
    react_flow.hit_max_iterations = False
    monkeypatch.setattr(followup_module, "update_summary_file", update)
    monkeypatch.setattr(followup_module, "get_messages", AsyncMock(return_value=[]))
    monkeypatch.setattr(followup_module, "get_versions", AsyncMock(return_value=[]))
    monkeypatch.setattr(followup_module, "ReActFlow", lambda **_: react_flow)
    monkeypatch.setattr(followup_module, "render_followup", lambda **_: "prompt")
    monkeypatch.setattr(agent, "_build_context", AsyncMock(return_value={"summary": "old", "file_tree": ""}))
    monkeypatch.setattr(agent, "_llm_metadata", lambda *_, **__: {}, raising=False)
    for name in ("emit", "_save_response", "_emit_file_diffs_summary"):
        monkeypatch.setattr(agent, name, AsyncMock(), raising=False)
    for name in ("_setup_trace", "_set_trace_output"):
        monkeypatch.setattr(agent, name, MagicMock(), raising=False)
    return update


async def test_run_updates_summary_when_turn_changed_files(monkeypatch: pytest.MonkeyPatch) -> None:
    agent = _make_agent(_FakeSandbox({}))
    update = _stub_run_dependencies(monkeypatch, agent)
    agent._diffs.record("src/App.tsx", "a\n", "b\n", is_new=False)

    await agent.run("change it")

    update.assert_awaited_once()
    assert update.await_args.kwargs["previous"] == "old"
    assert "+b" in update.await_args.kwargs["changes"]


async def test_run_skips_summary_when_turn_changed_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    agent = _make_agent(_FakeSandbox({}))
    update = _stub_run_dependencies(monkeypatch, agent)

    await agent.run("what does this do?")

    update.assert_not_awaited()


async def test_build_context_prefers_summary_file(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(followup_module, "get_project", AsyncMock(side_effect=AssertionError))

    context = await _make_agent(_FakeSandbox({"SUMMARY.md": "# Todo app"}))._build_context()

    assert context["summary"] == "# Todo app"


async def test_build_context_falls_back_to_column(monkeypatch: pytest.MonkeyPatch) -> None:
    project = type("P", (), {"summary": '{"summary": "A todo app", "tech_stack": ["React"], "features": ["Add"]}'})()
    monkeypatch.setattr(followup_module, "get_project", AsyncMock(return_value=project))

    context = await _make_agent(_FakeSandbox({}))._build_context()

    assert context["summary"] == "A todo app\nTech stack: React\nFeatures: Add\n"


async def test_summary_changes_window_starts_at_last_ai_version(monkeypatch: pytest.MonkeyPatch) -> None:
    versions = [
        type("E", (), {"payload": {"_ts": "2026-01-02T00:00:00", "author": "ai"}})(),
        type("E", (), {"payload": {"_ts": "2026-01-04T00:00:00", "author": "user"}})(),
    ]
    monkeypatch.setattr(followup_module, "get_versions", AsyncMock(return_value=versions))
    history = [
        ChatMessage(project_id="p1", role=ChatRole.user, content="old request", created_at="2026-01-01T00:00:00"),
        ChatMessage(project_id="p1", role=ChatRole.user, content="new request", created_at="2026-01-03T00:00:00"),
    ]
    agent = _make_agent(_FakeSandbox({}))
    agent._diffs.record("src/App.tsx", "a\n", "b\n", is_new=False)

    text = await agent._summary_changes(history, "done", agent._diffs.combined_diffs())

    assert "new request" in text
    assert "old request" not in text
    assert "done" in text


async def test_summary_changes_caps_only_the_diffs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(followup_module, "get_versions", AsyncMock(return_value=[]))
    monkeypatch.setattr(followup_module, "MAX_SUMMARY_DIFF_CHARS", 10)
    history = [ChatMessage(project_id="p1", role=ChatRole.user, content="request", created_at="2026-01-01T00:00:00")]
    agent = _make_agent(_FakeSandbox({}))
    agent._diffs.record("src/App.tsx", "a\n", "b" * 100, is_new=False)

    text = await agent._summary_changes(history, "the answer", agent._diffs.combined_diffs())

    assert "request" in text
    assert "the answer" in text
    assert len(text.split("Changed files:\n")[1]) == 10
