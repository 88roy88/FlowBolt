from collections import defaultdict
from enum import StrEnum
from unittest.mock import AsyncMock, patch

import pytest

from flow44 import feature_flags
from flow44.config import settings
from flow44.db.feature_flag import FeatureFlagTarget, FlagTargetType
from flow44.feature_flags import FlagSpec, get_enabled_flags, is_feature_enabled
from flow44.integrations.directory.client import directory_client


class _Flag(StrEnum):
    beta = "beta"
    other = "other"


GROUP_DN = "CN=Beta Testers,OU=Groups,DC=corp"


def _target(target_type: FlagTargetType, target_id: str = "", key: str = "beta") -> FeatureFlagTarget:
    return FeatureFlagTarget(flag_key=key, target_type=target_type.value, target_id=target_id)


@pytest.fixture(autouse=True)
def _registry():
    # Patched in place: admin.py and others import FLAGS by name.
    with patch.dict(feature_flags.FLAGS, {_Flag.beta: FlagSpec("Beta"), _Flag.other: FlagSpec("Other")}, clear=True):
        yield


def _by_flag(*targets: FeatureFlagTarget) -> dict[str, list[FeatureFlagTarget]]:
    grouped: dict[str, list[FeatureFlagTarget]] = defaultdict(list)
    for target in targets:
        grouped[target.flag_key].append(target)
    return grouped


def _with_targets(*targets: FeatureFlagTarget):
    return patch("flow44.feature_flags.list_flag_targets", AsyncMock(return_value=_by_flag(*targets)))


async def test_unconfigured_flag_is_off_by_default():
    with _with_targets():
        assert await get_enabled_flags("alice") == set()


async def test_enabled_for_all():
    with _with_targets(_target(FlagTargetType.everyone)):
        assert await get_enabled_flags("alice") == {"beta"}


async def test_enabled_for_admins_only(monkeypatch):
    monkeypatch.setattr(settings, "SYSTEM_ADMIN_IDS", ["admin-user"])
    with _with_targets(_target(FlagTargetType.admins)):
        assert await get_enabled_flags("admin-user") == {"beta"}
        assert await get_enabled_flags("alice") == set()


async def test_user_target():
    with _with_targets(_target(FlagTargetType.user, "alice@corp")):
        assert await get_enabled_flags("alice@corp") == {"beta"}
        assert await get_enabled_flags("bob@corp") == set()


async def test_group_target_matches_user_groups(monkeypatch):
    monkeypatch.setattr(directory_client, "get_user_group_ids", AsyncMock(return_value={GROUP_DN}))
    with _with_targets(_target(FlagTargetType.group, GROUP_DN)):
        assert await get_enabled_flags("alice") == {"beta"}


async def test_group_target_not_matching(monkeypatch):
    monkeypatch.setattr(directory_client, "get_user_group_ids", AsyncMock(return_value={"CN=Someone Else"}))
    with _with_targets(_target(FlagTargetType.group, GROUP_DN)):
        assert await get_enabled_flags("alice") == set()


@pytest.mark.parametrize(
    ("targets", "expected"),
    [
        pytest.param([_target(FlagTargetType.user, "bob")], set(), id="no-group-targets"),
        pytest.param(
            [_target(FlagTargetType.user, "alice"), _target(FlagTargetType.group, GROUP_DN)],
            {"beta"},
            id="already-on-by-user",
        ),
    ],
)
async def test_no_directory_lookup_when_groups_cant_matter(monkeypatch, targets, expected):
    lookup = AsyncMock(return_value=set())
    monkeypatch.setattr(directory_client, "get_user_group_ids", lookup)
    with _with_targets(*targets):
        assert await get_enabled_flags("alice") == expected
    lookup.assert_not_called()


async def test_flag_removed_from_code_is_ignored():
    with _with_targets(_target(FlagTargetType.everyone, key="retired")):
        assert await get_enabled_flags("alice") == set()


async def test_is_feature_enabled_reads_only_that_flag():
    lookup = AsyncMock(return_value=_by_flag(_target(FlagTargetType.everyone)))
    with patch("flow44.feature_flags.list_flag_targets", lookup):
        assert await is_feature_enabled("alice", _Flag.beta) is True
        assert await is_feature_enabled("alice", _Flag.other) is False
    assert [list(call.args[0]) for call in lookup.call_args_list] == [["beta"], ["other"]]
