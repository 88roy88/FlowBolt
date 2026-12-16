from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from flow44.ai.agents import project_summary


class _FakeSandbox:
    project_id = "p1"

    def __init__(self) -> None:
        self.files: dict[str, str] = {}

    async def write_file(self, path: str, content: str) -> None:
        self.files[path] = content


@pytest.fixture
def emit(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    mock = AsyncMock()
    monkeypatch.setattr(project_summary, "emit_transient", mock)
    return mock


async def _update(sandbox: _FakeSandbox) -> None:
    await project_summary.update_summary_file(sandbox, previous="old", changes="new", model=None, metadata={})  # type: ignore[arg-type]


async def test_update_writes_and_emits(monkeypatch: pytest.MonkeyPatch, emit: AsyncMock) -> None:
    monkeypatch.setattr(project_summary, "complete_chat", AsyncMock(return_value="# App\n"))
    sandbox = _FakeSandbox()

    await _update(sandbox)

    assert sandbox.files == {"SUMMARY.md": "# App"}
    emit.assert_awaited_once_with("p1", {"type": "file", "path": "SUMMARY.md", "content": "# App"})


@pytest.mark.parametrize("reply", ["```markdown\n# App\n```", "```\n# App\n```", "\n# App\n"])
async def test_update_strips_fences(monkeypatch: pytest.MonkeyPatch, emit: AsyncMock, reply: str) -> None:
    monkeypatch.setattr(project_summary, "complete_chat", AsyncMock(return_value=reply))
    sandbox = _FakeSandbox()

    await _update(sandbox)

    assert sandbox.files["SUMMARY.md"] == "# App"


async def test_update_skips_write_on_empty_reply(monkeypatch: pytest.MonkeyPatch, emit: AsyncMock) -> None:
    monkeypatch.setattr(project_summary, "complete_chat", AsyncMock(return_value="  ```\n```  "))
    sandbox = _FakeSandbox()

    await _update(sandbox)

    assert sandbox.files == {}
    emit.assert_not_awaited()


async def test_update_swallows_errors(monkeypatch: pytest.MonkeyPatch, emit: AsyncMock) -> None:
    monkeypatch.setattr(project_summary, "complete_chat", AsyncMock(side_effect=RuntimeError("boom")))
    sandbox = _FakeSandbox()

    await _update(sandbox)

    assert sandbox.files == {}
