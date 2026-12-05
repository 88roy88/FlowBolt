import asyncio
import mimetypes
from collections.abc import AsyncIterator

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel

from flow44.ai.attachments import MAX_ATTACHMENT_TEXT_CHARS, TEXT_EXTENSIONS, attachment_kind, image_size
from flow44.ai.document_text_extraction import (
    DOCUMENT_EXTENSION_TYPES,
    DocumentExtractionError,
    ExtractedText,
    extract_text,
    is_document,
)
from flow44.api.deps import Permission, ProjectDep, UserDep, require_permission
from flow44.config import settings
from flow44.db.uploads import Upload, UploadKind, get_upload, save_upload, upload_key
from flow44.integrations.s3 import s3_storage
from flow44.services.logging import log_bi_event

router = APIRouter(prefix="/api/uploads/{project_id}", tags=["uploads"])


class UploadResponse(BaseModel):
    id: str
    name: str
    content_type: str
    size_bytes: int
    width: int | None
    height: int | None
    # Whether the model gets only part of the file's text, and, for documents, whether it had any text at all.
    text_truncated: bool = False
    no_text: bool = False


def _resolve_content_type(header: str | None, name: str) -> str:
    content_type = (header or "").split(";")[0].strip().lower()
    if not content_type or content_type == "application/octet-stream":
        content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
    extension = name.rsplit(".", maxsplit=1)[-1].lower() if "." in name else ""
    if extension in DOCUMENT_EXTENSION_TYPES and not is_document(content_type):
        return DOCUMENT_EXTENSION_TYPES[extension]
    if extension in TEXT_EXTENSIONS and attachment_kind(content_type) != "text":
        return "text/plain"
    return content_type


def _too_large(limit: int, kind: str) -> HTTPException:
    noun = "Images" if kind == "image" else "Attachments"
    return HTTPException(status_code=413, detail=f"{noun} are limited to {limit // (1024 * 1024)} MB.")


async def _read_capped(chunks: AsyncIterator[bytes], limit: int) -> bytes | None:
    body = bytearray()
    async for chunk in chunks:
        body += chunk
        if len(body) > limit:
            return None
    return bytes(body)


async def _extract_document(name: str, content_type: str, body: bytes) -> ExtractedText:
    try:
        return await asyncio.to_thread(extract_text, content_type, body, MAX_ATTACHMENT_TEXT_CHARS)
    except DocumentExtractionError as exc:
        raise HTTPException(status_code=422, detail=f"Couldn't read text from {name}: {exc}") from exc


def _text_is_truncated(body: bytes) -> bool:
    # A UTF-8 character takes at least one byte, so a short body can't be over the limit.
    if len(body) <= MAX_ATTACHMENT_TEXT_CHARS:
        return False
    return len(body.decode("utf-8", errors="replace")) > MAX_ATTACHMENT_TEXT_CHARS


@router.post("/attachments")
async def post_attachment(
    project: ProjectDep,
    user_id: UserDep,
    request: Request,
    name: str = Query(min_length=1, max_length=255),
    _perms: set[Permission] = require_permission(Permission.write),
) -> UploadResponse:
    name = name.replace("\\", "/").rsplit("/", maxsplit=1)[-1]
    content_type = _resolve_content_type(request.headers.get("content-type"), name)
    kind = attachment_kind(content_type)
    if kind is None:
        raise HTTPException(status_code=415, detail=f"Can't attach files of type {content_type}.")
    limit = settings.UPLOAD_MAX_IMAGE_BYTES if kind == "image" else settings.UPLOAD_MAX_ATTACHMENT_BYTES
    if int(request.headers.get("content-length") or 0) > limit:
        raise _too_large(limit, kind)
    body = await _read_capped(request.stream(), limit)
    if body is None:
        raise _too_large(limit, kind)
    width, height = (image_size(body) if kind == "image" else None) or (None, None)

    extracted = await _extract_document(name, content_type, body) if is_document(content_type) else None

    upload = Upload(
        project_id=project.id,
        kind=UploadKind.attachment,
        name=name,
        s3_key="",
        content_type=content_type,
        size_bytes=len(body),
        width=width,
        height=height,
        created_by=user_id,
    )
    upload.s3_key = upload_key(project.id, upload.id)
    await s3_storage.put_upload(upload.s3_key, body, content_type)
    if extracted is not None:
        await s3_storage.put_extracted_text_file(upload.s3_key, extracted.text)
    upload = await save_upload(upload)

    log_bi_event("attachment_uploaded", content_type=content_type, size_bytes=upload.size_bytes)
    response = UploadResponse.model_validate(upload, from_attributes=True)
    if extracted is not None:
        response.text_truncated = extracted.truncated
        response.no_text = not extracted.text
    elif kind == "text":
        response.text_truncated = _text_is_truncated(body)
    return response


@router.get("/{upload_id}/content")
async def get_upload_content(
    project: ProjectDep,
    upload_id: str,
    _perms: set[Permission] = require_permission(Permission.read),
) -> Response:
    upload = await get_upload(project.id, upload_id)
    body = await s3_storage.read_upload(upload.s3_key) if upload else None
    if upload is None or body is None:
        raise HTTPException(status_code=404, detail="Upload not found")
    return Response(
        content=body,
        media_type=upload.content_type,
        headers={
            "Cache-Control": "private, max-age=31536000, immutable",
            "X-Content-Type-Options": "nosniff",
        },
    )
