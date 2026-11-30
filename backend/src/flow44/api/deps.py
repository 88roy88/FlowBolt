import logging
from collections.abc import AsyncIterator
from contextvars import ContextVar
from typing import Annotated, Any

import jwt
from fastapi import Cookie, Depends, HTTPException, WebSocketException, status
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, ConfigDict, ValidationError, model_validator
from starlette.requests import HTTPConnection

from flow44.auth.permissions import (
    DisplayRole,
    ImplicitRole,
    Permission,
    Role,
    get_admin_permissions,
    get_owner_permissions,
    get_role_permissions,
    has_permission,
    highest_role,
)
from flow44.config import settings
from flow44.db.platform_user import is_platform_user as db_is_platform_user
from flow44.db.platform_user_group import platform_group_ids
from flow44.db.project import Project
from flow44.db.project import get_project as db_get_project
from flow44.db.project_member import get_project_member
from flow44.db.project_member_group import list_project_groups
from flow44.integrations.directory.client import directory_client
from flow44.sandbox.main import PnpmSandbox
from flow44.sandbox.manager import sandbox_manager
from flow44.services.logging import _project_id as _log_project_id
from flow44.services.logging import _project_name as _log_project_name
from flow44.services.logging import _user_id as _log_user_id
from flow44.services.versioning import service as versioning

logger = logging.getLogger(__name__)


def _claim_with_suffix(payload: dict[str, object], suffix: str) -> str | None:
    """Return the first claim value whose key ends with ``suffix`` (e.g. ``/UniqueID``)."""
    for key, value in payload.items():
        if isinstance(key, str) and key.endswith(suffix) and isinstance(value, str) and value.strip():
            return value.strip()
    return None


class TokenPayload(BaseModel):
    """JWT payload. Custom claims arrive URL-prefixed (e.g. ``.../UniqueID``);
    the validator surfaces them as clean attributes. Unknown claims pass through."""

    model_config = ConfigDict(extra="allow")

    iss: str | None = None
    exp: int
    unique_id: str | None = None
    email: str | None = None
    given_name: str | None = None
    surname: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _surface_url_claims(cls, data: dict[str, object]) -> dict[str, object]:
        return data | {
            # Casefolded: tokens may send user@CORP, stored ids are lowercase.
            "unique_id": (_claim_with_suffix(data, "/UniqueID") or "").casefold(),
            "email": (_claim_with_suffix(data, "/emailaddress") or "").casefold(),
            "given_name": _claim_with_suffix(data, "/givenname"),
            "surname": _claim_with_suffix(data, "/surname"),
        }


class _AuthorizationHeader(APIKeyHeader):
    """Documents the header as a Swagger security scheme and also works on WebSocket routes.

    Older FastAPI versions type ``APIKeyHeader.__call__`` as ``request: Request``, which FastAPI cannot
    inject on a WebSocket route (``missing 1 required positional argument: 'request'``). Typing it as
    ``HTTPConnection`` works for both HTTP and WebSocket.
    """

    async def __call__(self, request: HTTPConnection) -> str | None:  # type: ignore[override]
        return request.headers.get(self.model.name) or None  # auto_error=False: missing header is just None


authorization_scheme = _AuthorizationHeader(name="Authorization", auto_error=False)


def get_authorization_header(
    authorization: str | None = Depends(authorization_scheme),
    flow44_token: str | None = Cookie(None, alias=settings.AUTH_COOKIE_NAME),
) -> str | None:
    raw = (authorization or flow44_token or "").strip()
    if not raw:
        return None
    return raw[7:].strip() if raw.lower().startswith("bearer ") else raw


TokenDep = Annotated[str | None, Depends(get_authorization_header)]


def decode_token(token: str) -> TokenPayload | None:
    """Verify signature and parse the payload into a TokenPayload. Returns None on any failure."""
    try:
        decoded = jwt.decode(
            token,
            settings.AUTH_JWT_PUBLIC_KEY,
            algorithms=[settings.AUTH_JWT_ALGORITHM],
        )
    except jwt.PyJWTError as e:
        logger.debug("JWT decode failed: %s", e)
        return None
    try:
        return TokenPayload.model_validate(decoded)
    except ValidationError as e:
        logger.debug("Token payload missing required claims: %s", e)
        return None


def validate_token(token: TokenDep) -> TokenPayload:
    """Require a valid signed token; no user_id claim needed."""
    if not token:
        raise HTTPException(status_code=401, detail="Authorization required")

    payload = decode_token(token)
    if payload is None:
        raise HTTPException(status_code=401, detail="Invalid or expired token")

    return payload


async def get_user_id(token: TokenDep) -> str:
    """Resolve a token to a user_id; a valid signed JWT with a ``/UniqueID`` claim is required.

    async so the log user_id set here reaches the endpoint (sync deps run in a threadpool).
    """
    payload = validate_token(token)
    if not payload.unique_id:
        raise HTTPException(status_code=401, detail="Token missing user identification")

    _log_user_id.set(payload.unique_id)
    return payload.unique_id


UserDep = Annotated[str, Depends(get_user_id)]


async def get_optional_user_id(token: TokenDep) -> str | None:
    payload = decode_token(token) if token else None
    if payload is None or not payload.unique_id:
        return None

    _log_user_id.set(payload.unique_id)
    return payload.unique_id


def is_admin(user_id: str) -> bool:
    return user_id in settings.SYSTEM_ADMIN_IDS


def resolve_role(project: Project, user_id: str, granted_role: Role | None) -> DisplayRole | None:
    if project.user_id == user_id:
        return ImplicitRole.owner
    if is_admin(user_id):
        return ImplicitRole.admin
    return granted_role


async def get_project_role(project: Project, user_id: str) -> DisplayRole | None:
    if role := resolve_role(project, user_id, None):
        return role
    member = await get_project_member(project.id, user_id)
    grants = await list_project_groups(project.id)
    user_group_ids = await directory_client.get_user_group_ids(user_id) if grants else set()
    roles = [Role(member.role)] if member else []
    roles += [Role(grant.role) for grant in grants if grant.group_id in user_group_ids]
    return highest_role(roles)


async def resolve_group_permissions(project_id: str, user_id: str) -> set[Permission]:
    grants = await list_project_groups(project_id)
    if not grants:
        return set()

    user_group_ids = await directory_client.get_user_group_ids(user_id)
    if not user_group_ids:
        return set()

    permissions: set[Permission] = set()
    for grant in grants:
        if grant.group_id in user_group_ids:
            permissions |= get_role_permissions(Role(grant.role))
    return permissions


async def _resolve_project_permissions(project: Project, user_id: str) -> set[Permission]:
    if project.user_id == user_id:
        return get_owner_permissions()

    permissions: set[Permission] = set()
    if is_admin(user_id):
        permissions |= get_admin_permissions()

    member = await get_project_member(project.id, user_id)
    if member is not None:
        permissions |= get_role_permissions(Role(member.role))

    permissions |= await resolve_group_permissions(project.id, user_id)
    return permissions


# Per-request cache: get_project and the permission dependencies both resolve the
# same (project, user) set, so resolving once avoids a second member lookup and
# directory-service round-trip. ContextVars are per-task, so this never leaks across requests;
# the key guards against reuse for a different project/user in the same task.
_perm_cache_per_request: ContextVar[tuple[tuple[str, str], set[Permission]] | None] = ContextVar(
    "_perm_cache_per_request", default=None
)


async def resolve_project_permissions(project: Project, user_id: str) -> set[Permission]:
    cached = _perm_cache_per_request.get()
    if cached is not None and cached[0] == (project.id, user_id):
        return cached[1]
    permissions = await _resolve_project_permissions(project, user_id)
    _perm_cache_per_request.set(((project.id, user_id), permissions))
    return permissions


def terminal_admin_only() -> bool:
    return settings.SANDBOX_MODE == "local"


def can_use_terminal(user_id: str) -> bool:
    return not terminal_admin_only() or is_admin(user_id)


async def get_project(project_id: str, user_id: UserDep) -> Project:
    project = await db_get_project(project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")

    if not await resolve_project_permissions(project, user_id):
        raise HTTPException(status_code=404, detail="Project not found")

    _log_project_id.set(project.id)
    _log_project_name.set(project.name)
    return project


ProjectDep = Annotated[Project, Depends(get_project)]


async def get_user_permissions(project: ProjectDep, user_id: UserDep) -> set[Permission]:
    permissions = await resolve_project_permissions(project, user_id)
    if not permissions:
        raise HTTPException(status_code=404, detail="Project not found")
    return permissions


PermissionsDep = Annotated[set[Permission], Depends(get_user_permissions)]


def require_permission(permission: Permission) -> Any:
    async def _check(user_permissions: PermissionsDep) -> set[Permission]:
        if not has_permission(user_permissions, permission):
            raise HTTPException(status_code=403, detail="Insufficient permissions")
        return user_permissions

    return Depends(_check)


async def require_writable_workspace(project: ProjectDep) -> AsyncIterator[None]:
    try:
        await versioning.require_writable(project.id)
    except versioning.WorkspaceLocked as exc:
        raise HTTPException(status_code=409, detail=exc.payload) from None
    yield
    await versioning.broadcast_dirty(project.id)


async def _is_platform_group_member(user_id: str) -> bool:
    group_ids = await platform_group_ids()
    if not group_ids:
        return False
    user_group_ids = await directory_client.get_user_group_ids(user_id)
    return bool(user_group_ids & group_ids)


async def has_platform_access(user_id: str) -> bool:
    if is_admin(user_id) or await db_is_platform_user(user_id):
        return True
    return await _is_platform_group_member(user_id)


async def require_platform_user(user_id: UserDep) -> str:
    if await has_platform_access(user_id):
        return user_id
    raise HTTPException(status_code=403, detail="Platform access required")


PlatformUserDep = Annotated[str, Depends(require_platform_user)]


# --- WebSocket variants ---


async def validate_ws_token(token: TokenDep) -> TokenPayload:
    """WS variant of validate_token: rejects the handshake instead of HTTP 401."""
    try:
        return validate_token(token)
    except HTTPException:
        raise WebSocketException(code=status.WS_1008_POLICY_VIOLATION) from None


async def get_ws_user_id(
    flow44_token: Annotated[str | None, Cookie(alias=settings.AUTH_COOKIE_NAME)] = None,
) -> str:
    """WS variant of get_user_id: raises WebSocketException so FastAPI rejects the handshake before accept."""
    try:
        return await get_user_id(flow44_token)
    except HTTPException:
        raise WebSocketException(code=status.WS_1008_POLICY_VIOLATION) from None


WsUserDep = Annotated[str, Depends(get_ws_user_id)]


async def get_ws_project(project_id: str, user_id: WsUserDep) -> Project:
    try:
        return await get_project(project_id, user_id)
    except HTTPException:
        raise WebSocketException(code=status.WS_1008_POLICY_VIOLATION) from None


WsProjectDep = Annotated[Project, Depends(get_ws_project)]


async def get_ws_permissions(project: WsProjectDep, user_id: WsUserDep) -> set[Permission]:
    permissions = await resolve_project_permissions(project, user_id)
    if not permissions:
        raise WebSocketException(code=status.WS_1008_POLICY_VIOLATION)
    return permissions


WsPermissionsDep = Annotated[set[Permission], Depends(get_ws_permissions)]


def require_ws_permission(permission: Permission) -> Any:
    async def _check(user_permissions: WsPermissionsDep) -> set[Permission]:
        if not has_permission(user_permissions, permission):
            raise WebSocketException(code=4403, reason="Insufficient permissions")
        return user_permissions

    return Depends(_check)


# --- Sandbox dependencies ---


async def get_sandbox(project: ProjectDep) -> PnpmSandbox:
    try:
        return await sandbox_manager.get_sandbox(project.id)
    except Exception as exc:
        raise HTTPException(status_code=404, detail=f"No sandbox found for project {project.id}") from exc


SandboxDep = Annotated[PnpmSandbox, Depends(get_sandbox)]


async def get_ws_sandbox(project: WsProjectDep) -> PnpmSandbox:
    try:
        return await sandbox_manager.get_sandbox(project.id)
    except Exception:
        logger.exception("Failed to get sandbox for project %s", project.id)
        raise WebSocketException(code=4404, reason="Sandbox not found") from None


WsSandboxDep = Annotated[PnpmSandbox, Depends(get_ws_sandbox)]
