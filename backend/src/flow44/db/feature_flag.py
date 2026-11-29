from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime
from enum import StrEnum

from sqlalchemy import Column, DateTime, func
from sqlmodel import Field, SQLModel, col, select

from flow44.db import database


class FlagTargetType(StrEnum):
    everyone = "everyone"
    admins = "admins"
    user = "user"
    group = "group"


class FeatureFlagTarget(SQLModel, table=True):
    __tablename__ = "feature_flag_targets"

    flag_key: str = Field(primary_key=True)
    target_type: str = Field(primary_key=True)
    target_id: str = Field(primary_key=True, default="")
    display_name: str = Field(default="")
    email: str = Field(default="")
    added_by: str = Field(default="")
    created_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), server_default=func.now(), nullable=False),
    )


async def list_flag_targets(keys: Iterable[str]) -> dict[str, list[FeatureFlagTarget]]:
    async with database.async_session() as session:
        result = await session.execute(
            select(FeatureFlagTarget)
            .where(col(FeatureFlagTarget.flag_key).in_(list(keys)))
            .order_by(col(FeatureFlagTarget.created_at))
        )
    targets: dict[str, list[FeatureFlagTarget]] = defaultdict(list)
    for target in result.scalars().all():
        targets[target.flag_key].append(target)
    return targets


async def add_flag_target(
    key: str,
    target_type: FlagTargetType,
    target_id: str,
    added_by: str,
    display_name: str = "",
    email: str = "",
) -> FeatureFlagTarget:
    """Raises IntegrityError if the target is already on this flag."""
    target = FeatureFlagTarget(
        flag_key=key,
        target_type=target_type.value,
        target_id=target_id,
        display_name=display_name,
        email=email,
        added_by=added_by,
    )
    async with database.async_session() as session:
        session.add(target)
        await session.commit()
        await session.refresh(target)
    return target


async def remove_flag_target(key: str, target_type: FlagTargetType, target_id: str) -> bool:
    async with database.async_session() as session:
        target = await session.get(FeatureFlagTarget, (key, target_type.value, target_id))
        if target is None:
            return False
        await session.delete(target)
        await session.commit()
        return True
