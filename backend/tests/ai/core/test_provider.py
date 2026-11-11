"""Tests for stream_chat."""

from __future__ import annotations

from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

import litellm
import pytest

from flow44.ai.core.provider import ContextWindowExceeded, _handle_litellm_errors, stream_chat, supports_vision
from flow44.config import settings

_MESSAGES = [{"role": "user", "content": "go"}]


def _chunk(content: str) -> SimpleNamespace:
    return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=content))])


def _fake_acompletion(count: int) -> tuple[Any, dict[str, Any]]:
    seen: dict[str, Any] = {}

    async def _stream() -> AsyncIterator[SimpleNamespace]:
        for i in range(count):
            yield _chunk(str(i))

    async def _acompletion(**kwargs: Any) -> AsyncIterator[SimpleNamespace]:
        seen.update(kwargs)
        return _stream()

    return _acompletion, seen


async def test_stream_yields_every_chunk_and_uses_the_stream_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    acompletion, seen = _fake_acompletion(count=3)
    monkeypatch.setattr(litellm, "acompletion", acompletion)

    assert [chunk async for chunk in stream_chat(_MESSAGES, "sys")] == ["0", "1", "2"]
    assert seen["timeout"] == settings.AI_STREAM_TIMEOUT
    assert seen["timeout"] != settings.AI_REQUEST_TIMEOUT


async def test_unprefixed_context_length_error_becomes_context_window_exceeded() -> None:
    error = litellm.BadRequestError("maximum context length is 600000 tokens", model="m", llm_provider="openai")

    with pytest.raises(ContextWindowExceeded):
        async with _handle_litellm_errors("m"):
            raise error


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("anthropic/claude-3-5-sonnet-20241022", True),
        ("bedrock/us.anthropic.Claude-unreleased-v1:0", True),
        ("minimax/minimax-m2.7", False),
    ],
)
def test_supports_vision_trusts_claude_ids_and_asks_litellm_otherwise(model: str, expected: bool) -> None:
    assert supports_vision(model) is expected


def test_supports_vision_trusts_configured_models(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "AI_VISION_MODELS", ["google/gemma-4-31b-it:free"])
    assert supports_vision("google/gemma-4-31b-it:free") is True
    assert supports_vision("minimax/minimax-m2.7") is False
