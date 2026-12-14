import asyncio
import base64
import io
import math
from collections.abc import Iterable
from typing import Literal

from PIL import ExifTags, Image, ImageOps

from flow44.ai.core.messages import ContentBlock, ImageContent, TextContent
from flow44.ai.core.provider import supports_vision
from flow44.ai.document_text_extraction import DOCUMENT_TYPES, is_document
from flow44.config import settings
from flow44.db.chat import ChatMessage, ChatRole
from flow44.db.uploads import Upload, get_uploads
from flow44.integrations.s3 import s3_storage

MAX_ATTACHMENTS_PER_MESSAGE = 10
MAX_ATTACHMENT_TEXT_CHARS = 100_000
_CHARS_PER_TOKEN = 4

IMAGE_TYPES = frozenset({"image/png", "image/jpeg", "image/gif", "image/webp"})
_TEXT_TYPES = frozenset({"text/plain", "text/csv", "text/markdown", "text/tab-separated-values", "application/json"})
TEXT_EXTENSIONS = frozenset(
    {
        *("txt", "log", "csv", "tsv", "md", "markdown", "json", "jsonl"),
        *("html", "htm", "css", "scss", "less", "svg", "xml"),
        *("js", "jsx", "mjs", "cjs", "ts", "tsx", "vue", "svelte"),
        *("py", "rb", "php", "java", "kt", "go", "rs", "c", "h", "cpp", "hpp", "cs", "swift", "scala"),
        *("sh", "bash", "ps1", "sql", "graphql", "gql"),
        *("yaml", "yml", "toml", "ini", "cfg", "conf"),
    }
)

AttachmentKind = Literal["image", "text"]


def attachment_kind(content_type: str) -> AttachmentKind | None:
    if content_type in IMAGE_TYPES:
        return "image"
    if content_type in _TEXT_TYPES or content_type in DOCUMENT_TYPES:
        return "text"
    return None


def unsupported_reason(uploads: Iterable[Upload], model: str | None) -> str | None:
    kinds = {attachment_kind(u.content_type) for u in uploads}
    if "image" in kinds and not supports_vision(model):
        return "The selected model can't read images. Pick a model with vision support."
    return None


def image_size(body: bytes) -> tuple[int, int] | None:
    try:
        with Image.open(io.BytesIO(body)) as image:
            width, height = image.size
            if image.getexif().get(ExifTags.Base.Orientation) in (5, 6, 7, 8):
                return height, width
            return width, height
    except (OSError, Image.DecompressionBombError):
        return None


def _shrink_image_if_large(content_type: str, body: bytes) -> tuple[str, bytes]:
    """Models downscale anything over AI_IMAGE_MAX_PIXELS, so sending more only costs upload time and tokens."""
    with Image.open(io.BytesIO(body)) as original:
        scale = math.sqrt(settings.AI_IMAGE_MAX_PIXELS / (original.width * original.height))
        if scale >= 1:
            return content_type, body
        image = ImageOps.exif_transpose(original)
        image.thumbnail((max(1, round(image.width * scale)), max(1, round(image.height * scale))))
        # A resized GIF only keeps one frame.
        image_format = "PNG" if original.format in (None, "GIF") else original.format
        out = io.BytesIO()
        image.save(out, format=image_format, quality=85)
        return Image.MIME[image_format], out.getvalue()


def text_for_model(body: bytes) -> tuple[str, bool]:
    text = body.decode("utf-8", errors="replace")
    return text[:MAX_ATTACHMENT_TEXT_CHARS], len(text) > MAX_ATTACHMENT_TEXT_CHARS


def _attachment_as_content_block(upload: Upload, body: bytes | None) -> ContentBlock:
    if body is None:
        return TextContent(text=f"[attachment no longer available: {upload.name}]")
    kind = attachment_kind(upload.content_type)
    if kind == "text":
        text, _ = text_for_model(body)
        return TextContent(text=f'<attachment name="{upload.name}">\n{text}\n</attachment>')
    try:
        content_type, body = _shrink_image_if_large(upload.content_type, body)
    except (OSError, Image.DecompressionBombError):
        return TextContent(text=f"[attached image couldn't be read: {upload.name}]")
    return ImageContent.from_data_uri(f"data:{content_type};base64,{base64.b64encode(body).decode()}")


async def _read_for_model(upload: Upload) -> bytes | None:
    if is_document(upload.content_type):
        return await s3_storage.read_extracted_text_file(upload.s3_key)
    return await s3_storage.read_upload(upload.s3_key)


async def _blocks_for(uploads: list[Upload]) -> list[ContentBlock]:
    bodies = await asyncio.gather(*(_read_for_model(u) for u in uploads))
    return await asyncio.gather(
        *(asyncio.to_thread(_attachment_as_content_block, u, body) for u, body in zip(uploads, bodies, strict=True))
    )


def _unreadable(upload: Upload, model: str | None) -> bool:
    return attachment_kind(upload.content_type) == "image" and not supports_vision(model)


def _placeholder(upload: Upload) -> TextContent:
    kind = attachment_kind(upload.content_type) or "file"
    return TextContent(text=f"[attached {kind} not shown, the selected model can't read it: {upload.name}]")


async def _readable_blocks(uploads: list[Upload], model: str | None) -> list[ContentBlock]:
    """Read the files; ones the model can't read become placeholders instead of provider errors."""
    readable = [u for u in uploads if not _unreadable(u, model)]
    loaded = dict(zip((u.id for u in readable), await _blocks_for(readable), strict=True))
    return [loaded.get(u.id) or _placeholder(u) for u in uploads]


async def load_attachment_blocks(project_id: str, upload_ids: list[str], model: str | None) -> list[ContentBlock]:
    return await _readable_blocks(await get_uploads(project_id, upload_ids), model)


def chars_estimate_of_upload(upload: Upload, model: str | None) -> int:
    if _unreadable(upload, model):
        return len(_placeholder(upload).text)
    kind = attachment_kind(upload.content_type)
    if kind == "image":
        # An image costs the model tokens, not its base64 length.
        return settings.AI_IMAGE_MAX_TOKENS * _CHARS_PER_TOKEN
    return min(upload.size_bytes, MAX_ATTACHMENT_TEXT_CHARS) + len(upload.name)


async def history_uploads(project_id: str, history: list[ChatMessage]) -> dict[str, list[Upload]]:
    """Map each user message id to its live uploads, without reading the files."""
    user_rows = [m for m in history if m.role == ChatRole.user and m.attachment_ids]
    uploads = {u.id: u for u in await get_uploads(project_id, [i for m in user_rows for i in m.attachment_ids or []])}
    return {m.id: [uploads[i] for i in m.attachment_ids or [] if i in uploads] for m in user_rows}


async def history_attachment_blocks(
    uploads: dict[str, list[Upload]], model: str | None
) -> dict[str, list[ContentBlock]]:
    message_ids = list(uploads)
    results = await asyncio.gather(*(_readable_blocks(uploads[mid], model) for mid in message_ids))
    return dict(zip(message_ids, results, strict=True))
