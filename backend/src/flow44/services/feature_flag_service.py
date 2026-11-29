from dataclasses import dataclass

from sqlalchemy.exc import IntegrityError

from flow44.db.feature_flag import (
    FeatureFlagTarget,
    FlagTargetType,
    add_flag_target,
    list_flag_targets,
    remove_flag_target,
)
from flow44.feature_flags import FLAGS

_SWITCH_TYPES = {FlagTargetType.everyone, FlagTargetType.admins}


class UnknownFlagError(Exception):
    pass


class InvalidTargetError(Exception):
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
    if target_type in _SWITCH_TYPES:
        return ""
    if not target_id:
        raise InvalidTargetError(target_type)
    # User ids are compared against the casefolded token UniqueID; group DNs are kept as the directory returns them.
    return target_id.casefold() if target_type == FlagTargetType.user else target_id


async def list_flags() -> list[FlagOverview]:
    targets_by_flag = await list_flag_targets(FLAGS.keys())
    overviews = []
    for key, spec in FLAGS.items():
        targets = targets_by_flag.get(key, [])
        types = {t.target_type for t in targets}
        overviews.append(
            FlagOverview(
                key=key,
                description=spec.description,
                enabled_for_all=FlagTargetType.everyone in types,
                enabled_for_admins=FlagTargetType.admins in types,
                targets=[t for t in targets if t.target_type not in _SWITCH_TYPES],
            )
        )
    return overviews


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
