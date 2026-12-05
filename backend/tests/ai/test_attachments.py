from __future__ import annotations

import base64
import io
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from PIL import Image

from flow44.ai.attachments import (
    _attachment_as_content_block,
    chars_estimate_of_upload,
    history_attachment_blocks,
    history_uploads,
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


def _image(width: int, height: int, image_format: str = "PNG") -> bytes:
    out = io.BytesIO()
    Image.new("RGBA" if image_format == "PNG" else "RGB", (width, height)).save(out, format=image_format)
    return out.getvalue()


def _data_uri(content_type: str, body: bytes) -> str:
    return f"data:{content_type};base64,{base64.b64encode(body).decode()}"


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
    bodies = {"key-old.png": _image(4, 4), "key-shot.png": _image(8, 8), "key-notes.txt": b"notes"}
    s3 = MagicMock()
    s3.read_upload = AsyncMock(side_effect=bodies.get)

    with (
        patch("flow44.ai.attachments.get_uploads", AsyncMock(return_value=[old, shot, notes])),
        patch("flow44.ai.attachments.s3_storage", s3),
        patch("flow44.ai.attachments.supports_vision", return_value=True),
    ):
        blocks = await history_attachment_blocks(await history_uploads("p", history), "m")

    [old_image] = blocks[history[0].id]
    assert old_image.image_url["url"] == _data_uri("image/png", bodies["key-old.png"])
    assert history[1].id not in blocks
    image, text = blocks[history[2].id]
    assert isinstance(image, ImageContent)
    assert image.image_url["url"] == _data_uri("image/png", bodies["key-shot.png"])
    assert text == TextContent(text='<attachment name="notes.txt">\nnotes\n</attachment>')


@pytest.mark.parametrize(("content_type", "image_format"), [("image/png", "PNG"), ("image/jpeg", "JPEG")])
def test_large_images_are_shrunk_for_the_model_in_their_own_format(
    monkeypatch: pytest.MonkeyPatch, content_type: str, image_format: str
) -> None:
    monkeypatch.setattr(settings, "AI_IMAGE_MAX_PIXELS", 100)

    block = _attachment_as_content_block(_upload("big", content_type), _image(40, 20, image_format))

    assert isinstance(block, ImageContent)
    prefix = f"data:{content_type};base64,"
    assert block.image_url["url"].startswith(prefix)
    with Image.open(io.BytesIO(base64.b64decode(block.image_url["url"].removeprefix(prefix)))) as shrunk:
        assert (shrunk.size, shrunk.mode) == ((14, 7), "RGBA" if image_format == "PNG" else "RGB")


def test_an_image_that_cannot_be_opened_becomes_a_note() -> None:
    block = _attachment_as_content_block(_upload("shot.png", "image/png"), b"not an image")

    assert block == TextContent(text="[attached image couldn't be read: shot.png]")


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
        cost = chars_estimate_of_upload(shot, "text-only")

    assert placeholder == TextContent(text="[attached image not shown, the selected model can't read it: shot.png]")
    assert cost == len(placeholder.text)
    assert text == TextContent(text='<attachment name="notes.txt">\nhello\n</attachment>')
    s3.read_upload.assert_awaited_once_with("key-notes.txt")


@pytest.mark.asyncio
async def test_a_document_reaches_the_model_as_its_extracted_text() -> None:
    report = _upload("report.pdf", "application/pdf")
    s3 = MagicMock()
    s3.read_extracted_text_file = AsyncMock(return_value=b"Quarterly numbers")
    s3.read_upload = AsyncMock(side_effect=AssertionError("the original file must not be read"))

    with patch("flow44.ai.attachments.s3_storage", s3):
        [block] = (await history_attachment_blocks({"m1": [report]}, "text-only"))["m1"]

    assert block == TextContent(text='<attachment name="report.pdf">\nQuarterly numbers\n</attachment>')
    s3.read_extracted_text_file.assert_awaited_once_with("key-report.pdf")
