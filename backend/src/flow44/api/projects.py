"""REST endpoints for project CRUD."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
from pydantic import BaseModel

from flow44.api.deps import (
    Permission,
    PlatformUserDep,
    ProjectDep,
    UserDep,
    can_use_terminal,
    get_project_role,
    has_platform_access,
    is_admin,
    require_permission,
    resolve_role,
    terminal_admin_only,
)
from flow44.auth.permissions import DisplayRole, ImplicitRole, get_admin_permissions, has_permission
from flow44.db.project import (
    Project,
    create_project,
    delete_project,
    rename_project,
    update_project_model,
)
from flow44.db.project_member import list_projects_for_user
from flow44.feature_flags import FeatureFlag, is_feature_enabled
from flow44.integrations.directory.client import directory_client
from flow44.integrations.s3 import s3_storage
from flow44.sandbox.idle_reaper import idle_reaper
from flow44.sandbox.manager import sandbox_manager
from flow44.services.logging import log_bi_event
from flow44.services.versioning import service as versioning
from flow44.workspace_gate import require_workspaces_enabled

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/projects", tags=["projects"])


class CreateProjectRequest(BaseModel):
    name: str


class RenameProjectRequest(BaseModel):
    name: str


class UpdateProjectModelRequest(BaseModel):
    model: str


class ProjectResponse(BaseModel):
    id: str
    user_id: str
    name: str
    created_at: str
    updated_at: str
    summary: str
    selected_model: str
    published_url: str | None = None
    published_at: str | None = None
    role: DisplayRole


def _serialize_project(project: Project, role: DisplayRole) -> ProjectResponse:
    return ProjectResponse.model_validate(project.model_dump(exclude={"data_sources"}) | {"role": role})


@router.get("/me")
async def get_current_user(user_id: UserDep) -> dict[str, Any]:
    return {
        "user_id": user_id,
        "is_admin": is_admin(user_id),
        "is_platform_user": await has_platform_access(user_id),
        "can_use_terminal": can_use_terminal(user_id),
        "terminal_admin_only": terminal_admin_only(),
    }


def _encode_cursor(project: Project) -> str:
    return base64.urlsafe_b64encode(json.dumps([project.created_at, project.id]).encode()).decode()


def _decode_cursor(cursor: str) -> tuple[str, str]:
    try:
        created_at, project_id = json.loads(base64.urlsafe_b64decode(cursor.encode()))
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="Invalid cursor") from None
    if not isinstance(created_at, str) or not isinstance(project_id, str):
        raise HTTPException(status_code=400, detail="Invalid cursor")
    return created_at, project_id


class ProjectListResponse(BaseModel):
    projects: list[ProjectResponse]
    next_cursor: str | None


@router.get("")
async def list_user_projects(
    user_id: UserDep,
    q: Annotated[str, Query(max_length=200)] = "",
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ProjectListResponse:
    user_perms = get_admin_permissions() if is_admin(user_id) else set()
    include_all = has_permission(user_perms, Permission.read)
    rows = await list_projects_for_user(
        user_id,
        group_ids=set() if include_all else await directory_client.get_user_group_ids(user_id),
        include_all=include_all,
        name_query=q.strip(),
        before=_decode_cursor(cursor) if cursor else None,
        limit=limit + 1,
    )
    page = rows[:limit]
    return ProjectListResponse(
        projects=[
            _serialize_project(p, role) for p, granted_role in page if (role := resolve_role(p, user_id, granted_role))
        ],
        next_cursor=_encode_cursor(page[-1][0]) if len(rows) > limit else None,
    )


@router.get("/{project_id}")
async def get_single_project(project: ProjectDep, user_id: UserDep) -> ProjectResponse:
    role = await get_project_role(project, user_id)
    if role is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return _serialize_project(project, role)


@router.post("", status_code=201)
async def create_new_project(body: CreateProjectRequest, user_id: PlatformUserDep) -> ProjectResponse:
    await require_workspaces_enabled(user_id)
    project = await create_project(body.name, user_id)
    log_bi_event("project_created", project_id=project.id, project_name=body.name)

    async def _create() -> None:
        from flow44.db.events import emit_event  # noqa: PLC0415

        try:
            await sandbox_manager.create_sandbox(project.id)
            await versioning.ensure_repo(project.id)
        except Exception:
            logger.exception("[projects] Sandbox creation failed for project %s", project.id)
            await emit_event(project.id, {"type": "error", "message": "Project setup failed"})

    asyncio.create_task(_create())
    return _serialize_project(project, ImplicitRole.owner)


@router.patch("/{project_id}/name", status_code=200)
async def rename_existing_project(
    project: ProjectDep,
    body: RenameProjectRequest,
    _perms: set[Permission] = require_permission(Permission.write),
) -> dict[str, bool]:
    if not body.name.strip():
        raise HTTPException(status_code=400, detail="Name cannot be empty")

    await rename_project(project.id, body.name.strip())
    return {"success": True}


@router.patch("/{project_id}/model", status_code=200)
async def update_project_selected_model(
    project: ProjectDep,
    body: UpdateProjectModelRequest,
    user_id: UserDep,
    _perms: set[Permission] = require_permission(Permission.write),
) -> dict[str, bool]:
    if not await is_feature_enabled(user_id, FeatureFlag.model_selector):
        raise HTTPException(status_code=403, detail="Choosing a model isn't enabled for you")
    await update_project_model(project.id, body.model)
    return {"success": True}


@router.delete("/{project_id}", status_code=204)
async def delete_existing_project(
    project: ProjectDep,
    background_tasks: BackgroundTasks,
    _perms: set[Permission] = require_permission(Permission.delete),
) -> None:
    idle_reaper.remove(project.id)
    await s3_storage.delete_published_prefix(project.id)
    await delete_project(project.id)
    log_bi_event("project_deleted")
    background_tasks.add_task(sandbox_manager.destroy_sandbox, project.id)


@router.post("/{project_id}/debug/reap", status_code=200)
async def debug_reap_sandbox(project_id: str) -> dict[str, str]:
    """DEBUG: Force-evict a sandbox as if the idle reaper triggered."""
    if not sandbox_manager.has_active_sandbox(project_id):
        return {"status": "already_sleeping", "project_id": project_id}

    await sandbox_manager.suspend_sandbox(project_id)
    idle_reaper.remove(project_id)
    return {"status": "reaped", "project_id": project_id}


@router.get("/debug/sandboxes", status_code=200)
async def debug_list_sandboxes() -> dict[str, Any]:
    """DEBUG: Show active sandbox count and which projects have live sandboxes."""
    active = sandbox_manager.active_project_ids()
    return {"count": len(active), "project_ids": active}
