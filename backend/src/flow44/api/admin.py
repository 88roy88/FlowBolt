import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy.exc import IntegrityError

from flow44.api.deps import UserDep, is_admin
from flow44.config import settings
from flow44.db.feature_flag import FlagTargetType
from flow44.db.page_view import ProjectViewCount, list_page_view_counts
from flow44.db.platform_user import (
    add_platform_user,
    list_platform_users,
    remove_platform_user,
)
from flow44.db.platform_user_group import (
    add_platform_group,
    list_platform_groups,
    remove_platform_group,
)
from flow44.db.project import Project, list_published_projects
from flow44.sandbox.base import workspace_path
from flow44.services import feature_flag_service as flags
from flow44.services.maintenance.platform_update import run_as_platform_update
from flow44.services.maintenance.pnpm_migration import configure_project_npmrc, reinstall_dependencies
from flow44.services.maintenance.restamp_vite_config import restamp_vite_config
from flow44.services.maintenance.runner import DEFAULT_CONCURRENCY, ProjectMaintenanceResult, run_over_projects
from flow44.services.maintenance.sandbox_file_permissions import fix_file_permissions
from flow44.services.maintenance.template_sync import sync_protected_template_files

router = APIRouter(prefix="/api/admin", tags=["admin"])


async def require_admin(user_id: UserDep) -> str:
    if not is_admin(user_id):
        raise HTTPException(status_code=403, detail="Admin access required")
    return user_id


AdminDep = Annotated[str, Depends(require_admin)]


@dataclass
class MaintenanceOptions:
    concurrency: int
    created_from: datetime | None
    created_to: datetime | None


def get_maintenance_options(
    concurrency: Annotated[int, Query(ge=1, description="How many projects to process at once.")] = DEFAULT_CONCURRENCY,
    created_from: Annotated[
        datetime | None,
        Query(
            description="Only projects created at or after this time (default: no lower bound).",
            examples=["2026-01-31", "2026-01-31T14:30:00Z"],
        ),
    ] = None,
    created_to: Annotated[
        datetime | None,
        Query(
            description="Only projects created at or before this time (default: no upper bound).",
            examples=["2026-02-28", "2026-02-28T23:59:59Z"],
        ),
    ] = None,
) -> MaintenanceOptions:
    return MaintenanceOptions(concurrency=concurrency, created_from=created_from, created_to=created_to)


MaintenanceDep = Annotated[MaintenanceOptions, Depends(get_maintenance_options)]


def _run_maintenance(
    operation: Callable[[Project], Awaitable[str]], options: MaintenanceOptions
) -> Awaitable[list[ProjectMaintenanceResult]]:
    return run_over_projects(
        operation,
        concurrency=options.concurrency,
        created_from=options.created_from,
        created_to=options.created_to,
    )


class InviteUserRequest(BaseModel):
    user_id: str
    display_name: str = ""


class PlatformUserResponse(BaseModel):
    user_id: str
    display_name: str
    invited_by: str
    created_at: datetime | None


class InviteGroupRequest(BaseModel):
    group_id: str  # AD distinguishedName (DN)
    group_name: str = ""
    email: str = ""


class PlatformGroupResponse(BaseModel):
    group_id: str
    group_name: str
    email: str
    invited_by: str
    created_at: datetime | None


class PublishedAppResponse(BaseModel):
    project_id: str
    name: str
    owner_id: str
    project_url: str  # projects.published_url — the slug, or the project id if none was chosen
    public_path: str
    created_at: str
    published_at: str
    app_type: str | None
    production_views: int
    preview_views: int


@router.get("/users")
async def list_users(user_id: AdminDep) -> list[PlatformUserResponse]:
    users = await list_platform_users()
    return [
        PlatformUserResponse(
            user_id=u.user_id, display_name=u.display_name, invited_by=u.invited_by, created_at=u.created_at
        )
        for u in users
    ]


@router.post("/users", status_code=201)
async def invite_user(user_id: AdminDep, body: InviteUserRequest) -> PlatformUserResponse:
    try:
        user = await add_platform_user(user_id=body.user_id, invited_by=user_id, display_name=body.display_name)
    except IntegrityError as exc:
        raise HTTPException(status_code=409, detail="User already has platform access") from exc
    return PlatformUserResponse(
        user_id=user.user_id, display_name=user.display_name, invited_by=user.invited_by, created_at=user.created_at
    )


@router.get("/published-apps")
async def list_published_apps(user_id: AdminDep) -> list[PublishedAppResponse]:
    """List every published project across the platform."""
    projects = await list_published_projects()
    view_counts = await list_page_view_counts([p.id for p in projects])
    no_views = ProjectViewCount(project_id="")
    return [
        PublishedAppResponse(
            project_id=p.id,
            name=p.name,
            owner_id=p.user_id,
            project_url=handle,
            public_path=f"/shared/{handle}",
            created_at=p.created_at,
            published_at=published_at,
            app_type=p.app_type,
            production_views=view_counts.get(p.id, no_views).production_views,
            preview_views=view_counts.get(p.id, no_views).preview_views,
        )
        # published_url/published_at are non-null for every row the query returns;
        # the walrus bindings narrow them for the type checker.
        for p in projects
        if (handle := p.published_url) is not None and (published_at := p.published_at) is not None
    ]


@router.delete("/users/{target_user_id}", status_code=204)
async def revoke_user(user_id: AdminDep, target_user_id: str) -> None:
    removed = await remove_platform_user(target_user_id)
    if not removed:
        raise HTTPException(status_code=404, detail="User not found")


@router.get("/groups")
async def list_groups(user_id: AdminDep) -> list[PlatformGroupResponse]:
    groups = await list_platform_groups()
    return [
        PlatformGroupResponse(
            group_id=g.group_id,
            group_name=g.group_name,
            email=g.email,
            invited_by=g.invited_by,
            created_at=g.created_at,
        )
        for g in groups
    ]


@router.post("/groups", status_code=201)
async def invite_group(user_id: AdminDep, body: InviteGroupRequest) -> PlatformGroupResponse:
    try:
        group = await add_platform_group(
            group_id=body.group_id, group_name=body.group_name, invited_by=user_id, email=body.email
        )
    except IntegrityError as exc:
        raise HTTPException(status_code=409, detail="Group already has platform access") from exc
    return PlatformGroupResponse(
        group_id=group.group_id,
        group_name=group.group_name,
        email=group.email,
        invited_by=group.invited_by,
        created_at=group.created_at,
    )


@router.delete("/groups/{group_id}", status_code=204)
async def revoke_group(user_id: AdminDep, group_id: str) -> None:
    removed = await remove_platform_group(group_id)
    if not removed:
        raise HTTPException(status_code=404, detail="Group not found")


class FlagTargetResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    target_type: FlagTargetType
    target_id: str
    display_name: str
    email: str
    added_by: str
    created_at: datetime | None


class FeatureFlagResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    key: str
    description: str
    enabled_for_all: bool
    enabled_for_admins: bool
    targets: list[FlagTargetResponse]


class AddFlagTargetRequest(BaseModel):
    target_type: FlagTargetType
    target_id: str = ""
    display_name: str = ""
    email: str = ""


@router.get("/flags")
async def list_flags(user_id: AdminDep) -> list[FeatureFlagResponse]:
    return [FeatureFlagResponse.model_validate(flag) for flag in await flags.list_flags()]


@router.post("/flags/{key}/targets", status_code=201)
async def add_target(user_id: AdminDep, key: str, body: AddFlagTargetRequest) -> FlagTargetResponse:
    try:
        target = await flags.add_target(
            key, body.target_type, body.target_id, user_id, display_name=body.display_name, email=body.email
        )
    except flags.UnknownFlagError as exc:
        raise HTTPException(status_code=404, detail="Unknown feature flag") from exc
    except flags.InvalidTargetError as exc:
        raise HTTPException(status_code=422, detail="A user or group target needs an id") from exc
    except flags.TargetAlreadyAddedError as exc:
        raise HTTPException(status_code=409, detail="Already on this flag") from exc
    return FlagTargetResponse.model_validate(target)


@router.delete("/flags/{key}/targets/{target_type}/{target_id:path}", status_code=204)
async def remove_target(user_id: AdminDep, key: str, target_type: FlagTargetType, target_id: str) -> None:
    try:
        await flags.remove_target(key, target_type, target_id)
    except flags.UnknownFlagError as exc:
        raise HTTPException(status_code=404, detail="Unknown feature flag") from exc
    except (flags.TargetNotFoundError, flags.InvalidTargetError) as exc:
        raise HTTPException(status_code=404, detail="Target not found") from exc


@router.post("/maintenance/fix-file-permissions", tags=["maintenance"])
async def fix_workspace_file_permissions(user_id: AdminDep, options: MaintenanceDep) -> list[ProjectMaintenanceResult]:
    """Make all workspace files world-writable. (new files will be world-writable already after os.umask(0))"""

    async def fix_permissions(project: Project) -> str:
        workspace_dir = workspace_path(project.id)
        return await asyncio.to_thread(fix_file_permissions, workspace_dir)

    return await _run_maintenance(fix_permissions, options)


@router.post("/maintenance/sync-protected-files", tags=["maintenance"])
async def sync_protected_files(user_id: AdminDep, options: MaintenanceDep) -> list[ProjectMaintenanceResult]:
    """Overwrite each project's template files with the up-to-date template if they differ."""

    async def sync_files(project: Project) -> str:
        workspace_dir = workspace_path(project.id)
        return await run_as_platform_update(
            project.id,
            lambda: asyncio.to_thread(sync_protected_template_files, workspace_dir, settings.TEMPLATE_DIR),
        )

    return await _run_maintenance(sync_files, options)


@router.post("/maintenance/configure-npmrc", tags=["maintenance"])
async def configure_projects_npmrc(user_id: AdminDep, options: MaintenanceDep) -> list[ProjectMaintenanceResult]:
    """Rewrite each project's .npmrc from the current npm/pnpm settings."""
    return await _run_maintenance(
        lambda project: run_as_platform_update(project.id, lambda: configure_project_npmrc(project.id)), options
    )


@router.post("/maintenance/reinstall-dependencies", tags=["maintenance"])
async def reinstall_project_dependencies(user_id: AdminDep, options: MaintenanceDep) -> list[ProjectMaintenanceResult]:
    """Refresh .npmrc, delete node_modules and reinstall so dependencies are hard-linked from the shared pnpm store."""

    async def reinstall(project: Project) -> str:
        return await run_as_platform_update(project.id, lambda: reinstall_dependencies(project.id))

    return await _run_maintenance(reinstall, options)


@router.post("/maintenance/restamp-vite-config", tags=["maintenance"])
async def restamp_projects_vite_config(user_id: AdminDep, options: MaintenanceDep) -> list[ProjectMaintenanceResult]:
    """Re-render each project's vite.config.ts from the template with the current auth settings."""

    async def restamp(project: Project) -> str:
        workspace_dir = workspace_path(project.id)
        return await run_as_platform_update(
            project.id,
            lambda: asyncio.to_thread(restamp_vite_config, workspace_dir, settings.TEMPLATE_DIR, project.id),
        )

    return await _run_maintenance(restamp, options)
