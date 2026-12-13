from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from flow44.config import settings
from flow44.logic.publish_form import PublishFormConfig, get_publish_form_config

router = APIRouter(prefix="/api/config", tags=["config"])


class ClientConfig(BaseModel):
    chat_message_max_chars: int
    app_description_max_chars: int
    publish_form: PublishFormConfig
    data_source_package_url: str | None
    data_source_trace_url: str | None
    enhance_max_chars: int
    enhance_min_words: int


@router.get("")
async def client_config() -> ClientConfig:
    return ClientConfig(
        chat_message_max_chars=settings.CHAT_MESSAGE_MAX_CHARS,
        app_description_max_chars=settings.APP_DESCRIPTION_MAX_CHARS,
        publish_form=get_publish_form_config(),
        data_source_package_url=settings.DATA_SOURCE_PACKAGE_URL,
        data_source_trace_url=settings.DATA_SOURCE_TRACE_URL,
        enhance_max_chars=settings.ENHANCE_MAX_CHARS,
        enhance_min_words=settings.ENHANCE_MIN_WORDS,
    )
