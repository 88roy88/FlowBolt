from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from flow44.api.deps import UserDep
from flow44.ai.attachments import IMAGE_TYPES, MAX_ATTACHMENT_TEXT_CHARS, MAX_ATTACHMENTS_PER_MESSAGE, TEXT_EXTENSIONS
from flow44.ai.document_text_extraction import DOCUMENT_EXTENSION_TYPES
from flow44.config import settings
from flow44.feature_flags import get_enabled_flags
from flow44.logic.publish_form import PublishFormConfig, get_publish_form_config

router = APIRouter(prefix="/api/config", tags=["config"])


class ClientConfig(BaseModel):
    chat_message_max_chars: int
    app_description_max_chars: int
    upload_max_attachment_bytes: int
    upload_max_image_bytes: int
    max_attachments_per_message: int
    max_attachment_text_chars: int
    attachment_image_types: list[str]
    attachment_text_extensions: list[str]
    attachment_document_extensions: list[str]
    publish_form: PublishFormConfig
    features: list[str]
    data_source_package_url: str | None
    data_source_trace_url: str | None


@router.get("")
async def client_config(user_id: UserDep) -> ClientConfig:
    return ClientConfig(
        chat_message_max_chars=settings.CHAT_MESSAGE_MAX_CHARS,
        app_description_max_chars=settings.APP_DESCRIPTION_MAX_CHARS,
        upload_max_attachment_bytes=settings.UPLOAD_MAX_ATTACHMENT_BYTES,
        upload_max_image_bytes=settings.UPLOAD_MAX_IMAGE_BYTES,
        max_attachments_per_message=MAX_ATTACHMENTS_PER_MESSAGE,
        max_attachment_text_chars=MAX_ATTACHMENT_TEXT_CHARS,
        attachment_image_types=sorted(IMAGE_TYPES),
        attachment_text_extensions=sorted(TEXT_EXTENSIONS),
        attachment_document_extensions=sorted(DOCUMENT_EXTENSION_TYPES),
        publish_form=get_publish_form_config(),
        features=sorted(await get_enabled_flags(user_id)),
        data_source_package_url=settings.DATA_SOURCE_PACKAGE_URL,
        data_source_trace_url=settings.DATA_SOURCE_TRACE_URL,
    )
