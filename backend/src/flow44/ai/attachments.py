import asyncio
import base64
from collections.abc import Iterable
from typing import Literal

from flow44.ai.core.messages import ContentBlock, FileContent, ImageContent, TextContent
from flow44.ai.core.provider import supports_pdf_input, supports_vision
from flow44.db.chat import ChatMessage, ChatRole
from flow44.db.uploads import Upload, get_uploads
from flow44.integrations.s3 import s3_storage

MAX_ATTACHMENTS_PER_MESSAGE = 10
_MAX_ATTACHMENT_TEXT_CHARS = 100_000
# The history budget counts characters, but an image costs the model tokens, not its base64 length.
# Uploads are downscaled to a 1568px long edge, which models bill at up to about 1,600 tokens;
# at ~4 characters per token that is 6,400 characters.
_IMAGE_HISTORY_CHARS = 1_600 * 4

_IMAGE_TYPES = frozenset({"image/png", "image/jpeg", "image/gif", "image/webp"})
_TEXT_TYPES = frozenset({"text/plain", "text/csv", "text/markdown", "text/tab-separated-values", "application/json"})

AttachmentKind = Literal["image", "pdf", "text"]


def attachment_kind(content_type: str) -> AttachmentKind | None:
    if content_type in _IMAGE_TYPES:
        return "image"
    if content_type == "application/pdf":
        return "pdf"
    if content_type in _TEXT_TYPES:
        return "text"
    return None


def unsupported_reason(uploads: Iterable[Upload], model: str | None) -> str | None:
    kinds = {attachment_kind(u.content_type) for u in uploads}
    if "image" in kinds and not supports_vision(model):
        return "The selected model can't read images. Pick a model with vision support."
    if "pdf" in kinds and not supports_pdf_input(model):
        return "The selected model can't read PDFs. Pick another model or paste the text."
    return None


def _to_block(upload: Upload, body: bytes | None) -> ContentBlock:
    if body is None:
        return TextContent(text=f"[attachment no longer available: {upload.name}]")
    kind = attachment_kind(upload.content_type)
    if kind == "text":
        text = body.decode("utf-8", errors="replace")[:_MAX_ATTACHMENT_TEXT_CHARS]
        return TextContent(text=f'<attachment name="{upload.name}">\n{text}\n</attachment>')
    data_uri = f"data:{upload.content_type};base64,{base64.b64encode(body).decode()}"
    return ImageContent.from_data_uri(data_uri) if kind == "image" else FileContent.from_data_uri(data_uri)


async def _blocks_for(uploads: list[Upload]) -> list[ContentBlock]:
    bodies = await asyncio.gather(*(s3_storage.read_upload(u.s3_key) for u in uploads))
    return [_to_block(u, body) for u, body in zip(uploads, bodies, strict=True)]


async def load_attachment_blocks(project_id: str, upload_ids: list[str]) -> list[ContentBlock]:
    return await _blocks_for(await get_uploads(project_id, upload_ids))


def _unreadable(upload: Upload, model: str | None) -> bool:
    kind = attachment_kind(upload.content_type)
    return (kind == "image" and not supports_vision(model)) or (kind == "pdf" and not supports_pdf_input(model))


def _placeholder(upload: Upload) -> TextContent:
    kind = attachment_kind(upload.content_type) or "file"
    return TextContent(text=f"[attached {kind} not shown, the selected model can't read it: {upload.name}]")


def history_chars(upload: Upload, model: str | None) -> int:
    """What an attachment costs against the character-based history budget, judged before it is read."""
    if _unreadable(upload, model):
        return len(_placeholder(upload).text)
    kind = attachment_kind(upload.content_type)
    if kind == "image":
        return _IMAGE_HISTORY_CHARS
    if kind == "text":
        return min(upload.size_bytes, _MAX_ATTACHMENT_TEXT_CHARS) + len(upload.name)
    return -(-upload.size_bytes // 3) * 4  # base64 length


async def history_uploads(project_id: str, history: list[ChatMessage]) -> dict[str, list[Upload]]:
    """Map each user message id to its live uploads, without reading the files."""
    user_rows = [m for m in history if m.role == ChatRole.user and m.attachment_ids]
    uploads = {u.id: u for u in await get_uploads(project_id, [i for m in user_rows for i in m.attachment_ids or []])}
    return {m.id: [uploads[i] for i in m.attachment_ids or [] if i in uploads] for m in user_rows}


async def history_attachment_blocks(
    uploads: dict[str, list[Upload]], model: str | None
) -> dict[str, list[ContentBlock]]:
    """Read the files for these messages. Files the model can't read become placeholders, not provider errors."""

    async def blocks(rows: list[Upload]) -> list[ContentBlock]:
        readable = [u for u in rows if not _unreadable(u, model)]
        loaded = dict(zip((u.id for u in readable), await _blocks_for(readable), strict=True))
        return [loaded.get(u.id) or _placeholder(u) for u in rows]

    message_ids = list(uploads)
    results = await asyncio.gather(*(blocks(uploads[mid]) for mid in message_ids))
    return dict(zip(message_ids, results, strict=True))
