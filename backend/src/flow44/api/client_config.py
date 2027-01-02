from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from flow44.api.deps import UserDep
from flow44.config import settings
from flow44.feature_flags import get_enabled_flags
from flow44.logic.publish_form import PublishFormConfig, get_publish_form_config

router = APIRouter(prefix="/api/config", tags=["config"])


class ClientConfig(BaseModel):
    chat_message_max_chars: int
    app_description_max_chars: int
    publish_form: PublishFormConfig
    features: list[str]
    data_source_package_url: str | None
    data_source_trace_url: str | None


@router.get("")
async def client_config(user_id: UserDep) -> ClientConfig:
    return ClientConfig(
        chat_message_max_chars=settings.CHAT_MESSAGE_MAX_CHARS,
        app_description_max_chars=settings.APP_DESCRIPTION_MAX_CHARS,
        publish_form=get_publish_form_config(),
        features=sorted(await get_enabled_flags(user_id)),
        data_source_package_url=settings.DATA_SOURCE_PACKAGE_URL,
        data_source_trace_url=settings.DATA_SOURCE_TRACE_URL,
    )
