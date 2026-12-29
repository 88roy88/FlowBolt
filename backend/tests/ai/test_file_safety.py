"""Tests for backend-enforced generated app file safety."""

from __future__ import annotations

import pytest

from flow44.ai.file_safety import (
    SYNCABLE_TEMPLATE_FILE_PATTERNS,
    FileSafetyError,
    _is_protected,
    format_rejection_feedback,
    is_protected_path_for_user,
    is_read_only_path_for_user,
    normalized_path_or_reject,
    protected_file_rules,
    screen_generated_files,
)


@pytest.mark.parametrize(
    "path",
    [
        "package.json",
        "pnpm-lock.yaml",
        "src/features/package.json",
        "vite.config.ts",
        "index.html",
        ".env.local",
        "src/main.tsx",
        "src/vite-env.d.ts",
        "src/platform/internal/README.md",
        ".git/hooks/post-checkout",
        ".git/config",
        ".gitignore",
    ],
)
def test_protected_generated_app_files_are_rejected(path: str) -> None:
    with pytest.raises(FileSafetyError):
        normalized_path_or_reject(path)


def test_normal_app_source_file_is_allowed() -> None:
    assert normalized_path_or_reject("src/components/AssetMap.tsx") == "src/components/AssetMap.tsx"


@pytest.mark.parametrize(
    "path",
    [
        "/src/App.tsx",
        "\\src\\App.tsx",
        "C:\\src\\App.tsx",
        "C:src\\App.tsx",
        "\\\\server\\share\\src\\App.tsx",
        "../src/App.tsx",
        "src/../App.tsx",
    ],
)
def test_unsafe_generated_paths_are_rejected(path: str) -> None:
    with pytest.raises(FileSafetyError):
        normalized_path_or_reject(path)


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("./src/components/AssetMap.tsx", "src/components/AssetMap.tsx"),
        ("src/components/AssetMap.tsx", "src/components/AssetMap.tsx"),
        ("src/./components/AssetMap.tsx", "src/components/AssetMap.tsx"),
        ("src\\components\\AssetMap.tsx", "src/components/AssetMap.tsx"),
    ],
)
def test_generated_path_is_normalized_for_posix_and_windows_paths(path: str, expected: str) -> None:
    assert normalized_path_or_reject(path) == expected


def test_screen_generated_files_rejects_protected_and_normalizes() -> None:
    files = [
        ("src/components/AssetMap.tsx", "a"),
        ("package.json", "b"),
        ("./src/App.tsx", "c"),
        ("../escape.ts", "d"),
    ]

    safe, rejections = screen_generated_files(files)

    assert safe == [
        ("src/components/AssetMap.tsx", "a"),
        ("src/App.tsx", "c"),
    ]
    assert len(rejections) == 2
    assert all(isinstance(r, FileSafetyError) for r in rejections)


def test_screen_generated_files_rejects_absolute_path() -> None:
    files = [("/etc/passwd", "content")]

    safe, rejections = screen_generated_files(files)

    assert safe == []
    assert len(rejections) == 1


def test_format_rejection_feedback_lists_each_rejection() -> None:
    feedback = format_rejection_feedback([FileSafetyError("first reason"), FileSafetyError("second reason")])

    assert "These files were rejected and not written:" in feedback
    assert "- first reason" in feedback
    assert "- second reason" in feedback
    assert "re-emit it in the same flowArtifact format" in feedback


def test_file_safety_prompt_context_uses_contract_values() -> None:
    context = protected_file_rules()

    assert "src/main.tsx" in context["protected_paths"]
    assert "**/package.json" in context["protected_patterns"]
    assert "src/platform/**" in context["protected_patterns"]
    assert "**/vite.config.*" in context["protected_patterns"]


def test_gitignore_syncs_from_the_template() -> None:
    # Projects predating a template ignore rule must pick it up, or the dev server log lands in git.
    assert "**/.gitignore" in SYNCABLE_TEMPLATE_FILE_PATTERNS


def test_git_internals_never_sync_from_the_template() -> None:
    assert "**/.git/**" not in SYNCABLE_TEMPLATE_FILE_PATTERNS


@pytest.mark.parametrize(
    "path", ["/src/main.tsx", "\\src\\main.tsx", "src//main.tsx", "/SRC/Main.tsx", "/src/api/x.ts"]
)
def test_workspace_paths_are_normalized_before_the_protection_check(path: str) -> None:
    assert is_protected_path_for_user(path)
    assert is_read_only_path_for_user(path)


@pytest.mark.parametrize("path", ["/package.json", "/index.html", "/src/features/package.json", "public\\index.html"])
def test_users_may_edit_files_the_agent_may_not(path: str) -> None:
    assert is_protected_path_for_user(path)
    assert not is_read_only_path_for_user(path)
    with pytest.raises(FileSafetyError):
        normalized_path_or_reject(path.lstrip("/"))


def test_normal_file_is_neither_protected_nor_read_only() -> None:
    assert not is_protected_path_for_user("/src/App.tsx")
    assert not is_read_only_path_for_user("/src/App.tsx")


@pytest.mark.parametrize(
    "path",
    [
        "src/main.tsx",
        "SRC/Main.TSX",
        "src/main.tsx.bak",
        "other/src/main.tsx",
        "src/api",
        "src/api/a/b/c.ts",
        "src/apix/a.ts",
        "other/src/api/a.ts",
        "package.json",
        "a/b/package.json",
        "mypackage.json",
        ".env",
        "config/.env.local",
        "env",
        ".git",
        ".git/config",
        "a/.git/hooks/x",
        ".github/workflows/ci.yml",
        "vite.config.ts",
        "a/vite.config.d/file.ts",
        "scripts/my-template-guard.js",
        "template_guard/file.ts",
        "src/App.tsx",
    ],
)
def test_user_check_matches_the_agent_check(path: str) -> None:
    assert is_protected_path_for_user(path) == _is_protected(path)
