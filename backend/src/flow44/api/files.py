import posixpath
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from flow44.ai.agents.project_summary import SUMMARY_PATH
from flow44.api.deps import Permission, SandboxDep, require_permission, require_writable_workspace
from flow44.sandbox.search_mixin import SearchToolError
from flow44.services.logging import log_bi_event

router = APIRouter(prefix="/api/files/{project_id}", tags=["files"])


def _reject_summary(*paths: str) -> None:
    if any(posixpath.normpath(p.replace("\\", "/")).lstrip("/").lower() == SUMMARY_PATH.lower() for p in paths):
        raise HTTPException(status_code=403, detail=f"{SUMMARY_PATH} is maintained automatically")


class WriteFileRequest(BaseModel):
    path: str
    content: str


class CreateFileRequest(BaseModel):
    path: str
    content: str = ""


class RenamePathRequest(BaseModel):
    old_path: str
    new_path: str


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    case_sensitive: bool = False
    word_match: bool = False
    use_regex: bool = False
    max_results: int = Field(default=500, ge=1, le=2000)


class SearchHit(BaseModel):
    line: int = Field(ge=1, description="Line number (1-indexed)")
    column: int = Field(ge=1, description="Column number (1-indexed)")
    preview: str = Field(description="Preview of the line containing the match")


class SearchResultFile(BaseModel):
    path: str = Field(description="File path (workspace-relative, starts with /)")
    uri: str = Field(description="File URI for Monaco editor")
    hits: list[SearchHit] = Field(description="All matches found in this file")


class SearchResponse(BaseModel):
    query: str = Field(description="The search query that was executed")
    results: list[SearchResultFile] = Field(description="Results grouped by file")


@router.get("/tree")
async def get_file_tree(
    sandbox: SandboxDep,
    _perms: set[Permission] = require_permission(Permission.read),
) -> list[dict[str, Any]]:
    try:
        tree = await sandbox.list_files()
        return [entry.model_dump() for entry in tree]
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@router.get("/file/content")
async def get_file_content(
    sandbox: SandboxDep,
    path: str = Query(...),
    _perms: set[Permission] = require_permission(Permission.read),
) -> dict[str, str]:
    try:
        content = await sandbox.read_file(path)
        return {"path": path, "content": content}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from None


@router.put("/file/content")
async def put_file_content(
    sandbox: SandboxDep,
    body: WriteFileRequest,
    _perms: set[Permission] = require_permission(Permission.write),
    _writable: None = Depends(require_writable_workspace),
) -> dict[str, str]:
    _reject_summary(body.path)
    try:
        await sandbox.write_file(body.path, body.content)
        log_bi_event("code_edited_manually", file_path=body.path)
        return {"status": "ok", "path": body.path}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from None


@router.post("/file")
async def post_create_file(
    sandbox: SandboxDep,
    body: CreateFileRequest,
    _perms: set[Permission] = require_permission(Permission.write),
    _writable: None = Depends(require_writable_workspace),
) -> dict[str, str]:
    _reject_summary(body.path)
    try:
        await sandbox.create_file(body.path, body.content)

        file_type = body.path.split(".")[-1] if "." in body.path else ""
        log_bi_event("file_created", file_path=body.path, file_type=file_type, created_by="user")

        return {"status": "ok", "path": body.path}
    except FileExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from None


@router.patch("/file")
async def patch_rename_file(
    sandbox: SandboxDep,
    body: RenamePathRequest,
    _perms: set[Permission] = require_permission(Permission.write),
    _writable: None = Depends(require_writable_workspace),
) -> dict[str, str]:
    _reject_summary(body.old_path, body.new_path)
    try:
        await sandbox.rename_file(body.old_path, body.new_path)
        log_bi_event("file_renamed", old_path=body.old_path, new_path=body.new_path)
        return {"status": "ok", "old_path": body.old_path, "new_path": body.new_path}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except FileExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from None


@router.delete("/file")
async def delete_entry(
    sandbox: SandboxDep,
    path: str = Query(...),
    _perms: set[Permission] = require_permission(Permission.write),
    _writable: None = Depends(require_writable_workspace),
) -> dict[str, str]:
    _reject_summary(path)
    try:
        await sandbox.delete_file(path)
        log_bi_event("file_deleted", file_path=path, deleted_by="user")
        return {"status": "ok", "path": path}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from None
    except OSError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@router.post("/file/upload")
async def post_upload_entry(
    sandbox: SandboxDep,
    path: str = Query(...),
    body: bytes = Body(...),
    _perms: set[Permission] = require_permission(Permission.write),
    _writable: None = Depends(require_writable_workspace),
) -> dict[str, str]:
    _reject_summary(path)
    try:
        await sandbox.write_binary_file(path, body)
        file_type = path.rsplit(".", maxsplit=1)[-1] if "." in path else ""
        log_bi_event("file_created", file_path=path, file_type=file_type, created_by="user")
        return {"status": "ok", "path": path}
    except FileExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from None


@router.get("/grep")
async def get_grep(
    sandbox: SandboxDep,
    pattern: str = Query(...),
    path: str = Query(default="/"),
    file_pattern: str | None = Query(default=None),
    _perms: set[Permission] = require_permission(Permission.read),
) -> dict[str, Any]:
    try:
        matches = await sandbox.grep(pattern, path, file_pattern)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from None
    except SearchToolError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    return {"matches": [{"file": m.file, "line": m.line, "content": m.content} for m in matches]}


@router.post("/search")
async def post_search(
    sandbox: SandboxDep,
    body: SearchRequest,
    _perms: set[Permission] = require_permission(Permission.read),
) -> SearchResponse:
    """Search using ripgrep with column positions for frontend integration."""
    try:
        # Use grep with column tracking
        # Build pattern based on options
        pattern = body.query
        if not body.case_sensitive and body.use_regex:
            # For regex mode, use (?i) flag for case-insensitive
            pattern = f"(?i){pattern}"

        matches = await sandbox.grep(
            pattern=pattern,
            path="/",
            file_pattern=None,
            max_results=body.max_results,
            with_column=True,
            case_sensitive=body.case_sensitive,
            word_match=body.word_match,
            fixed_strings=not body.use_regex,  # Use literal search when regex is off
        )

        # Group matches by file
        files_dict: dict[str, list[SearchHit]] = {}
        for m in matches:
            if m.file not in files_dict:
                files_dict[m.file] = []
            files_dict[m.file].append(
                SearchHit(
                    line=m.line,
                    column=m.column or 1,  # Default to column 1 if not available
                    preview=m.content.strip()[:200],  # Limit preview length
                )
            )

        return SearchResponse(
            query=body.query,
            results=[SearchResultFile(path=file, uri=f"file://{file}", hits=hits) for file, hits in files_dict.items()],
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from None
    except SearchToolError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
