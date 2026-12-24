import glob
import logging
import re
from pathlib import PurePosixPath, PureWindowsPath
from typing import NamedTuple, TypedDict

logger = logging.getLogger(__name__)


class FileSafetyError(ValueError):
    pass


class ProtectedFileRules(TypedDict):
    protected_paths: list[str]
    protected_patterns: list[str]


class ScreenedFiles(NamedTuple):
    safe: list[tuple[str, str]]
    rejections: list[FileSafetyError]


_PROTECTED_APP_FILE_PATHS: tuple[str, ...] = (
    "src/main.tsx",
    "src/config.ts",
    "src/vite-env.d.ts",
)

_PROTECTED_APP_FILE_PATTERNS: tuple[str, ...] = (
    "**/.git/**",
    "**/.gitignore",
    "src/api/**",
    "src/auth/**",
    "src/platform/**",
    "**/package.json",
    "**/package-lock.json",
    "**/pnpm-lock.yaml",
    "**/index.html",
    "**/.env*",
    "**/vite.config.*",
    "**/*template-guard*",
    "**/*template_guard*",
)

# Off limits to the AI, but users may still change the content (not rename or delete).
_USER_EDITABLE_FILE_PATTERNS: tuple[str, ...] = (
    "**/package.json",
    "**/index.html",
)

# Protected paths that can diverge per project.
_SYNC_EXCLUDED_PATTERNS: frozenset[str] = frozenset(
    {
        "**/.git/**",
        "**/index.html",
        "**/package.json",
        "**/pnpm-lock.yaml",
        "**/.env*",
        "**/vite.config.*",  # configured per project with stamp_vite.config.
        "src/main.tsx",  # can potentially contain package context tags.
        "src/config.ts",  # debatable, but people might be tempted to put consts here manually.
    }
)

# Protected paths that are safe to overwrite verbatim from the template.
SYNCABLE_TEMPLATE_FILE_PATTERNS: frozenset[str] = (
    frozenset(_PROTECTED_APP_FILE_PATHS) | frozenset(_PROTECTED_APP_FILE_PATTERNS)
) - _SYNC_EXCLUDED_PATTERNS


def _is_protected(normalized_path: str) -> bool:
    path = PurePosixPath(normalized_path)
    return any(
        path.full_match(p, case_sensitive=False) for p in (*_PROTECTED_APP_FILE_PATHS, *_PROTECTED_APP_FILE_PATTERNS)
    )


# The protected list as one regex: the file tree checks every file, so matching pattern by pattern is too slow.
# Must answer exactly like _is_protected, which the agents use.
_PROTECTED_FOR_USER_REGEX = re.compile(
    "|".join(
        glob.translate(p, recursive=True, include_hidden=True, seps="/")
        for p in (*_PROTECTED_APP_FILE_PATHS, *_PROTECTED_APP_FILE_PATTERNS)
    ),
    re.IGNORECASE,
)


def _normalize_workspace_path(path: str) -> str:
    return PurePosixPath(path.replace("\\", "/").lstrip("/")).as_posix()


def is_protected_path_for_user(path: str) -> bool:
    """Whether users may not rename, delete or create this path. Does not resolve `..`."""
    return _PROTECTED_FOR_USER_REGEX.match(_normalize_workspace_path(path)) is not None


def is_read_only_path_for_user(path: str) -> bool:
    """Whether users may not change the content of this path. Does not resolve `..`."""
    normalized = PurePosixPath(_normalize_workspace_path(path))
    return is_protected_path_for_user(path) and not any(
        normalized.full_match(p, case_sensitive=False) for p in _USER_EDITABLE_FILE_PATTERNS
    )


def protected_file_rules() -> ProtectedFileRules:
    return {
        "protected_paths": list(_PROTECTED_APP_FILE_PATHS),
        "protected_patterns": list(_PROTECTED_APP_FILE_PATTERNS),
    }


def normalized_path_or_reject(path: str) -> str:
    parsed = PureWindowsPath(path)
    if parsed.drive or parsed.root or not parsed.parts or ".." in parsed.parts:
        raise FileSafetyError(f"Unsafe generated file path: {path}")
    normalized = parsed.as_posix()
    if _is_protected(normalized):
        raise FileSafetyError(f"AI generation may not edit protected file: {normalized}")
    return normalized


def screen_generated_files(generated: list[tuple[str, str]]) -> ScreenedFiles:
    safe: list[tuple[str, str]] = []
    rejections: list[FileSafetyError] = []
    for path, content in generated:
        try:
            safe.append((normalized_path_or_reject(path), content))
        except FileSafetyError as exc:
            logger.warning("Rejecting generated file: %s", exc)
            rejections.append(exc)
    return ScreenedFiles(safe, rejections)


def format_rejection_feedback(rejections: list[FileSafetyError]) -> str:
    lines = "\n".join(f"- {rejection}" for rejection in rejections)
    return (
        "These files were rejected and not written:\n"
        f"{lines}\n"
        "If a file is still needed, re-emit it in the same flowArtifact format using an allowed path."
    )
