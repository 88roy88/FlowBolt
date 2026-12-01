from __future__ import annotations

import base64
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from flow44.ai.attachments import (
    history_attachment_blocks,
    history_uploads,
    load_attachment_blocks,
    unsupported_reason,
    upload_chars_estimate,
)
from flow44.ai.core.messages import ImageContent, TextContent
from flow44.config import settings
from flow44.db.chat import ChatMessage, ChatRole
from flow44.db.uploads import Upload, UploadKind


def _upload(name: str, content_type: str) -> Upload:
    return Upload(
        project_id="p",
        kind=UploadKind.attachment,
        name=name,
        s3_key=f"key-{name}",
        content_type=content_type,
        size_bytes=1,
        created_by="u",
    )


def _user(content: str, uploads: list[Upload]) -> ChatMessage:
    return ChatMessage(
        project_id="p", role=ChatRole.user, content=content, attachment_ids=[u.id for u in uploads] or None
    )


@pytest.mark.asyncio
async def test_every_turn_keeps_its_files() -> None:
    old, shot, notes = (
        _upload("old.png", "image/png"),
        _upload("shot.png", "image/png"),
        _upload("notes.txt", "text/plain"),
    )
    history = [_user("first", [old]), _user("second", []), _user("third", [shot, notes])]
    s3 = MagicMock()
    s3.read_upload = AsyncMock(side_effect=lambda key: b"body:" + key.encode())

    with (
        patch("flow44.ai.attachments.get_uploads", AsyncMock(return_value=[old, shot, notes])),
        patch("flow44.ai.attachments.s3_storage", s3),
        patch("flow44.ai.attachments.supports_vision", return_value=True),
    ):
        blocks = await history_attachment_blocks(await history_uploads("p", history), "m")

    [old_image] = blocks[history[0].id]
    assert old_image.image_url["url"] == "data:image/png;base64," + base64.b64encode(b"body:key-old.png").decode()
    assert history[1].id not in blocks
    image, text = blocks[history[2].id]
    assert isinstance(image, ImageContent)
    assert image.image_url["url"] == "data:image/png;base64," + base64.b64encode(b"body:key-shot.png").decode()
    assert text == TextContent(text='<attachment name="notes.txt">\nbody:key-notes.txt\n</attachment>')


@pytest.mark.asyncio
async def test_a_file_missing_from_storage_becomes_a_note() -> None:
    shot = _upload("shot.png", "image/png")
    history = [_user("hi", [shot])]
    s3 = MagicMock()
    s3.read_upload = AsyncMock(return_value=None)

    with (
        patch("flow44.ai.attachments.s3_storage", s3),
        patch("flow44.ai.attachments.supports_vision", return_value=True),
    ):
        blocks = await history_attachment_blocks({history[0].id: [shot]}, "m")

    assert blocks[history[0].id] == [TextContent(text="[attachment no longer available: shot.png]")]


@pytest.mark.asyncio
async def test_files_the_model_cannot_read_become_placeholders_and_are_not_read() -> None:
    shot, notes = _upload("shot.png", "image/png"), _upload("notes.txt", "text/plain")
    s3 = MagicMock()
    s3.read_upload = AsyncMock(return_value=b"hello")

    with (
        patch("flow44.ai.attachments.s3_storage", s3),
        patch("flow44.ai.attachments.supports_vision", return_value=False),
    ):
        [placeholder, text] = (await history_attachment_blocks({"m1": [shot, notes]}, "text-only"))["m1"]
        cost = upload_chars_estimate(shot, "text-only")

    assert placeholder == TextContent(text="[attached image not shown, the selected model can't read it: shot.png]")
    assert cost == len(placeholder.text)
    assert text == TextContent(text='<attachment name="notes.txt">\nhello\n</attachment>')
    s3.read_upload.assert_awaited_once_with("key-notes.txt")


def test_upload_chars_estimate_works_without_reading_the_file() -> None:
    image, notes = _upload("a.png", "image/png"), _upload("notes.txt", "text/plain")
    image.size_bytes = notes.size_bytes = 3_000_000

    with patch("flow44.ai.attachments.supports_vision", return_value=True):
        assert upload_chars_estimate(image, "m") == settings.AI_IMAGE_MAX_TOKENS * 4
        assert upload_chars_estimate(notes, "m") == 100_000 + len("notes.txt")


def test_unsupported_reason_refuses_images_for_models_without_vision() -> None:
    image, text = _upload("a.png", "image/png"), _upload("c.txt", "text/plain")

    with patch("flow44.ai.attachments.supports_vision", return_value=False):
        assert unsupported_reason([text], "m") is None
        assert "images" in (unsupported_reason([text, image], "m") or "")


@pytest.mark.asyncio
async def test_load_attachment_blocks_replaces_files_the_model_cannot_read() -> None:
    shot = _upload("shot.png", "image/png")
    s3 = MagicMock()
    s3.read_upload = AsyncMock(return_value=b"png")

    with (
        patch("flow44.ai.attachments.get_uploads", AsyncMock(return_value=[shot])),
        patch("flow44.ai.attachments.s3_storage", s3),
        patch("flow44.ai.attachments.supports_vision", return_value=False),
    ):
        blocks = await load_attachment_blocks("p", [shot.id], "text-only")

    assert blocks == [TextContent(text="[attached image not shown, the selected model can't read it: shot.png]")]
    s3.read_upload.assert_not_awaited()
