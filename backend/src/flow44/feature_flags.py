from dataclasses import dataclass
from enum import StrEnum

from flow44.auth.permissions import is_admin
from flow44.db.feature_flag import FeatureFlagTarget, FlagTargetType, list_flag_targets
from flow44.integrations.directory.client import directory_client


class FeatureFlag(StrEnum):
    workspace_blacklist = "workspace_blacklist"
    workspace_whitelist = "workspace_whitelist"
    model_selector = "model_selector"
    unsandboxed_preview = "unsandboxed_preview"


@dataclass(frozen=True)
class FlagSpec:
    description: str


FLAGS: dict[FeatureFlag, FlagSpec] = {
    FeatureFlag.workspace_blacklist: FlagSpec(
        "Users it's turned on for can't open, edit or create projects, for when the backend is overloaded. "
        "Published apps and the admin panel keep working.",
    ),
    FeatureFlag.workspace_whitelist: FlagSpec(
        "Users it's turned on for keep working, even if they're also on the blacklist.",
    ),
    FeatureFlag.model_selector: FlagSpec(
        "Show the model dropdown in the chat input. When off, chats use the project's model.",
    ),
    FeatureFlag.unsandboxed_preview: FlagSpec(
        "Remove the sandbox attribute from the builder's preview iframe. "
        "Allows the PDF viewer to render inside <embed>, "
        "but also lets the previewed app navigate the whole builder page (top-level navigation).",
    ),
}


async def get_enabled_flags(user_id: str) -> set[str]:
    return await _get_enabled_among(user_id, FLAGS)


async def is_feature_enabled(user_id: str, flag: FeatureFlag) -> bool:
    return bool(await _get_enabled_among(user_id, {flag: FLAGS[flag]}))


async def _get_enabled_among(user_id: str, flags: dict[FeatureFlag, FlagSpec]) -> set[str]:
    targets_by_flag = await list_flag_targets(flags.keys())
    admin = is_admin(user_id)

    def matches(target: FeatureFlagTarget) -> bool:
        match target.target_type:
            case FlagTargetType.everyone:
                return True
            case FlagTargetType.admins:
                return admin
            case FlagTargetType.user:
                return target.target_id == user_id
        return False

    enabled: set[str] = set()
    group_targets: dict[str, set[str]] = {}
    for key in flags:
        targets = targets_by_flag.get(key, [])
        if any(matches(t) for t in targets):
            enabled.add(key)
        elif groups := {t.target_id for t in targets if t.target_type == FlagTargetType.group}:
            group_targets[key] = groups

    if group_targets:
        user_groups = await directory_client.get_user_group_ids(user_id)
        enabled |= {key for key, groups in group_targets.items() if groups & user_groups}
    return enabled
