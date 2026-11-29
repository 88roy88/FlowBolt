from dataclasses import dataclass

from sqlalchemy.exc import IntegrityError

from flow44.db.feature_flag import (
    FeatureFlagTarget,
    FlagState,
    FlagTargetType,
    add_flag_target,
    list_flag_states,
    remove_flag_target,
    update_flag,
)
from flow44.feature_flags import FLAGS


class UnknownFlagError(Exception):
    pass


class TargetAlreadyAddedError(Exception):
    pass


class TargetNotFoundError(Exception):
    pass


@dataclass
class FlagOverview:
    key: str
    description: str
    enabled_for_all: bool
    enabled_for_admins: bool
    targets: list[FeatureFlagTarget]


def _require_flag_exists(key: str) -> None:
    if key not in FLAGS:
        raise UnknownFlagError(key)


def _normalize_target_id(target_type: FlagTargetType, target_id: str) -> str:
    # User ids are compared against the casefolded token UniqueID; group DNs are kept as the directory returns them.
    return target_id.casefold() if target_type == FlagTargetType.user else target_id


async def list_flags() -> list[FlagOverview]:
    states = await list_flag_states(FLAGS.keys())
    overviews = []
    for key, spec in FLAGS.items():
        state = states.get(key) or FlagState(key=key)
        overviews.append(
            FlagOverview(
                key=key,
                description=spec.description,
                enabled_for_all=state.enabled_for_all,
                enabled_for_admins=state.enabled_for_admins,
                targets=state.targets,
            )
        )
    return overviews


async def update_switches(
    key: str, updated_by: str, *, enabled_for_all: bool | None = None, enabled_for_admins: bool | None = None
) -> None:
    _require_flag_exists(key)
    await update_flag(key, updated_by, enabled_for_all=enabled_for_all, enabled_for_admins=enabled_for_admins)


async def add_target(
    key: str,
    target_type: FlagTargetType,
    target_id: str,
    added_by: str,
    display_name: str = "",
    email: str = "",
) -> FeatureFlagTarget:
    _require_flag_exists(key)
    try:
        return await add_flag_target(
            key,
            target_type,
            _normalize_target_id(target_type, target_id),
            added_by=added_by,
            display_name=display_name,
            email=email,
        )
    except IntegrityError as exc:
        raise TargetAlreadyAddedError(key, target_id) from exc


async def remove_target(key: str, target_type: FlagTargetType, target_id: str) -> None:
    _require_flag_exists(key)
    if not await remove_flag_target(key, target_type, _normalize_target_id(target_type, target_id)):
        raise TargetNotFoundError(key, target_id)
