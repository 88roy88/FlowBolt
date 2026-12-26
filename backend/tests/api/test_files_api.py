"""Integration tests for file CRUD/upload API endpoints."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from flow44.api.deps import get_sandbox, require_writable_workspace
from flow44.main import app
from flow44.sandbox.base import BaseSandbox, SandboxInfo
from flow44.sandbox.filesystem_mixin import FileSystemMixin
from flow44.sandbox.search_mixin import GrepMatch, SearchToolError

PROJECT_ID = "test-project-files-api"


class APITestSandbox(FileSystemMixin, BaseSandbox):
    def exec(self, command: str) -> AsyncIterator[str]:  # type: ignore[override]
        raise NotImplementedError

    async def _spawn_background(self, name: str, command: str, env: dict[str, str]) -> None:
        raise NotImplementedError

    def create_pty(self):  # type: ignore[override]
        raise NotImplementedError

    @classmethod
    def find_pids_in_port_range(cls, port_start: int, port_end: int) -> list[tuple[int, int]]:
        raise NotImplementedError

    @classmethod
    def kill_pid(cls, pid: int) -> None:
        raise NotImplementedError


def _override_sandbox(workspace_dir: Path) -> APITestSandbox:
    info = SandboxInfo(project_id=PROJECT_ID, workspace_dir=str(workspace_dir), port=0)
    return APITestSandbox(info)


client = TestClient(app)


@pytest.fixture(autouse=True)
def _unlocked_workspace():
    # The lock has its own suite; these tests are about file CRUD.
    app.dependency_overrides[require_writable_workspace] = lambda: None
    yield
    app.dependency_overrides.pop(require_writable_workspace, None)


def test_create_entry_and_conflict(tmp_path: Path) -> None:
    sandbox = _override_sandbox(tmp_path)
    app.dependency_overrides[get_sandbox] = lambda project_id: sandbox
    try:
        response = client.post(
            f"/api/files/{PROJECT_ID}/file",
            json={"path": "/src/new.ts", "content": "export const x = 1;\n"},
        )
        assert response.status_code == 200
        assert (tmp_path / "src" / "new.ts").read_text(encoding="utf-8") == "export const x = 1;\n"

        conflict_response = client.post(
            f"/api/files/{PROJECT_ID}/file",
            json={"path": "/src/new.ts", "content": "duplicate"},
        )
        assert conflict_response.status_code == 409
    finally:
        app.dependency_overrides.pop(get_sandbox, None)


def test_rename_entry_success_and_failures(tmp_path: Path) -> None:
    sandbox = _override_sandbox(tmp_path)
    (tmp_path / "src").mkdir(parents=True)
    (tmp_path / "src" / "old.ts").write_text("old-content", encoding="utf-8")
    (tmp_path / "src" / "existing.ts").write_text("existing", encoding="utf-8")

    app.dependency_overrides[get_sandbox] = lambda project_id: sandbox
    try:
        response = client.patch(
            f"/api/files/{PROJECT_ID}/file",
            json={"old_path": "/src/old.ts", "new_path": "/src/new.ts"},
        )
        assert response.status_code == 200
        assert not (tmp_path / "src" / "old.ts").exists()
        assert (tmp_path / "src" / "new.ts").read_text(encoding="utf-8") == "old-content"

        missing_response = client.patch(
            f"/api/files/{PROJECT_ID}/file",
            json={"old_path": "/src/missing.ts", "new_path": "/src/unused.ts"},
        )
        assert missing_response.status_code == 404

        conflict_response = client.patch(
            f"/api/files/{PROJECT_ID}/file",
            json={"old_path": "/src/new.ts", "new_path": "/src/existing.ts"},
        )
        assert conflict_response.status_code == 409
    finally:
        app.dependency_overrides.pop(get_sandbox, None)


def _write(root: Path, *paths: str) -> None:
    for path in paths:
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text("original", encoding="utf-8")


@pytest.fixture
def workspace(tmp_path: Path) -> Iterator[Path]:
    _write(
        tmp_path,
        "src/main.tsx",
        "src/App.tsx",
        "package.json",
        "index.html",
        "config/.env",
        "widgets/package.json",
        "stuff/session.ts",
    )
    sandbox = _override_sandbox(tmp_path)
    app.dependency_overrides[get_sandbox] = lambda project_id: sandbox
    yield tmp_path
    app.dependency_overrides.pop(get_sandbox, None)


@pytest.mark.parametrize(
    ("method", "url", "kwargs"),
    [
        pytest.param(
            "put",
            "/file/content",
            {"json": {"path": "/src/main.tsx", "content": "x"}},
            id="save-protected-file",
        ),
        pytest.param(
            "put",
            "/file/content",
            {"json": {"path": "/src/x/../main.tsx", "content": "x"}},
            id="save-protected-file-through-dotdot",
        ),
        pytest.param(
            "put",
            "/file/content",
            {"json": {"path": "/new/package.json", "content": "x"}},
            id="save-cannot-create-package-json",
        ),
        pytest.param("post", "/file", {"json": {"path": "/src/api/client.ts"}}, id="create-inside-protected-folder"),
        pytest.param("post", "/file", {"json": {"path": "/new/index.html"}}, id="create-index-html"),
        pytest.param(
            "patch",
            "/file",
            {"json": {"old_path": "/src/main.tsx", "new_path": "/src/entry.tsx"}},
            id="rename-protected-file",
        ),
        pytest.param(
            "patch",
            "/file",
            {"json": {"old_path": "/src/App.tsx", "new_path": "/src/x/../config.ts"}},
            id="rename-onto-protected-path",
        ),
        pytest.param(
            "patch",
            "/file",
            {"json": {"old_path": "/package.json", "new_path": "/old.json"}},
            id="rename-package-json",
        ),
        pytest.param(
            "patch",
            "/file",
            {"json": {"old_path": "/src", "new_path": "/source"}},
            id="rename-folder-holding-protected-file",
        ),
        pytest.param(
            "patch",
            "/file",
            {"json": {"old_path": "/config", "new_path": "/settings"}},
            id="rename-folder-holding-hidden-env",
        ),
        pytest.param(
            "patch",
            "/file",
            {"json": {"old_path": "/stuff", "new_path": "/src/auth"}},
            id="rename-folder-into-protected-place",
        ),
        pytest.param("delete", "/file", {"params": {"path": "/index.html"}}, id="delete-index-html"),
        pytest.param(
            "delete",
            "/file",
            {"params": {"path": "/src/x/../main.tsx"}},
            id="delete-protected-file-through-dotdot",
        ),
        pytest.param("delete", "/file", {"params": {"path": "/src"}}, id="delete-folder-holding-protected-file"),
        pytest.param("delete", "/file", {"params": {"path": "/widgets"}}, id="delete-folder-holding-package-json"),
        pytest.param("delete", "/file", {"params": {"path": "/"}}, id="delete-workspace-root"),
        pytest.param(
            "post",
            "/file/upload",
            {"params": {"path": "/vite.config.ts"}, "content": b"x"},
            id="upload-protected-file",
        ),
        pytest.param(
            "post",
            "/file/upload",
            {"params": {"path": "/src/x/../api/a.bin"}, "content": b"x"},
            id="upload-into-protected-folder-through-dotdot",
        ),
    ],
)
def test_writes_touching_protected_files_are_forbidden(
    workspace: Path, method: str, url: str, kwargs: dict[str, Any]
) -> None:
    before = {p.relative_to(workspace): p.read_bytes() for p in workspace.rglob("*") if p.is_file()}

    response = client.request(method.upper(), f"/api/files/{PROJECT_ID}{url}", **kwargs)

    assert response.status_code == 403
    assert {p.relative_to(workspace): p.read_bytes() for p in workspace.rglob("*") if p.is_file()} == before


@pytest.mark.parametrize("path", ["/package.json", "/index.html", "/widgets/package.json"])
def test_user_can_save_package_json_and_index_html(workspace: Path, path: str) -> None:
    response = client.put(f"/api/files/{PROJECT_ID}/file/content", json={"path": path, "content": "edited"})

    assert response.status_code == 200
    assert (workspace / path.lstrip("/")).read_text(encoding="utf-8") == "edited"


def test_tree_marks_protected_entries(workspace: Path) -> None:
    _write(workspace, "src/api/client.ts")
    response = client.get(f"/api/files/{PROJECT_ID}/tree")

    assert response.status_code == 200
    flags: dict[str, tuple[bool, bool]] = {}
    blocked: set[str] = set()
    pending = response.json()
    while pending:
        entry = pending.pop()
        flags[entry["path"].replace("\\", "/")] = (entry["protected"], entry["read_only"])
        if entry["create_upload_blocked"]:
            blocked.add(entry["path"].replace("\\", "/"))
        pending.extend(entry["children"] or [])

    assert flags["/src"] == (True, False)
    assert flags["/src/main.tsx"] == (True, True)
    assert flags["/src/App.tsx"] == (False, False)
    assert flags["/package.json"] == (True, False)
    assert flags["/widgets"] == (True, False)
    # Protected only by a hidden file the tree doesn't list.
    assert flags["/config"] == (True, False)
    assert flags["/stuff"] == (False, False)
    assert blocked == {"/src/api"}


def test_delete_entry_non_empty_directory(tmp_path: Path) -> None:
    sandbox = _override_sandbox(tmp_path)
    (tmp_path / "src" / "assets").mkdir(parents=True)
    (tmp_path / "src" / "assets" / "logo.svg").write_text("<svg />", encoding="utf-8")

    app.dependency_overrides[get_sandbox] = lambda project_id: sandbox
    try:
        response = client.delete(
            f"/api/files/{PROJECT_ID}/file",
            params={"path": "/src"},
        )
        assert response.status_code == 200
        assert not (tmp_path / "src").exists()
    finally:
        app.dependency_overrides.pop(get_sandbox, None)


def test_upload_entry_writes_binary_and_conflict(tmp_path: Path) -> None:
    sandbox = _override_sandbox(tmp_path)
    app.dependency_overrides[get_sandbox] = lambda project_id: sandbox
    payload = b"\x89PNG\r\n\x1a\n"
    try:
        response = client.post(
            f"/api/files/{PROJECT_ID}/file/upload",
            params={"path": "/src/assets/logo.png"},
            content=payload,
            headers={"Content-Type": "application/octet-stream"},
        )
        assert response.status_code == 200
        assert (tmp_path / "src" / "assets" / "logo.png").read_bytes() == payload

        conflict_response = client.post(
            f"/api/files/{PROJECT_ID}/file/upload",
            params={"path": "/src/assets/logo.png"},
            content=b"new-content",
            headers={"Content-Type": "application/octet-stream"},
        )
        assert conflict_response.status_code == 409
    finally:
        app.dependency_overrides.pop(get_sandbox, None)


def test_search_entry_returns_matches(tmp_path: Path) -> None:
    class SearchSandbox(APITestSandbox):
        async def grep(self, *args, **kwargs):  # type: ignore[override]
            return [GrepMatch(file="/src/types.ts", line=1, column=18, content="export interface Todo {")]

    info = SandboxInfo(project_id=PROJECT_ID, workspace_dir=str(tmp_path), port=0)
    sandbox = SearchSandbox(info)
    app.dependency_overrides[get_sandbox] = lambda project_id: sandbox
    try:
        response = client.post(
            f"/api/files/{PROJECT_ID}/search",
            json={
                "query": "Todo",
                "case_sensitive": False,
                "word_match": False,
                "use_regex": False,
                "max_results": 100,
            },
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["results"]
        assert payload["results"][0]["path"] == "/src/types.ts"
        assert payload["results"][0]["hits"][0]["preview"] == "export interface Todo {"
    finally:
        app.dependency_overrides.pop(get_sandbox, None)


def test_search_entry_returns_503_when_search_tool_is_unavailable(tmp_path: Path) -> None:
    class SearchUnavailableSandbox(APITestSandbox):
        async def grep(self, *args, **kwargs):  # type: ignore[override]
            raise SearchToolError("ripgrep (rg) is required for search but was not found in PATH")

    info = SandboxInfo(project_id=PROJECT_ID, workspace_dir=str(tmp_path), port=0)
    sandbox = SearchUnavailableSandbox(info)
    app.dependency_overrides[get_sandbox] = lambda project_id: sandbox
    try:
        response = client.post(
            f"/api/files/{PROJECT_ID}/search",
            json={
                "query": "Todo",
                "case_sensitive": False,
                "word_match": False,
                "use_regex": False,
                "max_results": 100,
            },
        )
        assert response.status_code == 503
        assert "ripgrep (rg) is required for search" in response.json()["detail"]
    finally:
        app.dependency_overrides.pop(get_sandbox, None)
