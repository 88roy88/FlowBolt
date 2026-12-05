import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from flow44.ai.core.opik_utils import flush_opik_traces, setup_opik_tracing
from flow44.api import (
    admin,
    bi_events,
    chat,
    client_config,
    data_source_api,
    directory,
    errors,
    export,
    files,
    iaagent,
    members,
    models,
    preview,
    project_data_sources_api,
    projects,
    publish,
    server_log,
    shared,
    swagger_ui,
    terminal,
    uploads,
)
from flow44.api.deps import validate_token, validate_ws_token
from flow44.config import settings
from flow44.db.database import init_db
from flow44.db.project import list_all_projects
from flow44.integrations.s3 import s3_storage
from flow44.logic.publish_form import validate_publish_form_config
from flow44.sandbox.idle_reaper import idle_reaper
from flow44.sandbox.manager import sandbox_manager
from flow44.services.heartbeat_reaper import heartbeat_reaper
from flow44.services.logging import setup_logging
from flow44.services.run_abort import abort_listener

if os.name == "posix":
    # Sandbox workspaces live on an NFS PVC written to by pods with varying uids; the default umask
    # (022) strips write permission from files this process creates so other pods can't write to them.
    os.umask(0)

setup_logging(settings.LOG_FILE_PATH, settings.ENVIRONMENT)

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    setup_opik_tracing()
    validate_publish_form_config()

    logger.info("Initialising database...")
    await init_db()
    logger.info("Database ready.")

    logger.info("Restoring existing sandbox workspaces...")

    live_projects = await list_all_projects()

    live_project_ids = {p.id for p in live_projects}
    await sandbox_manager.reconcile_workspaces(live_project_ids)
    logger.info("Sandbox restoration complete.")

    idle_reaper.start()
    logger.info("Idle reaper started (TTL=%ds).", settings.SANDBOX_IDLE_TTL_SECONDS)

    heartbeat_reaper.start()
    logger.info("Heartbeat reaper started (stale=%ds).", settings.AGENT_RUN_STALE_TIMEOUT)

    abort_listener.start()
    logger.info("Abort listener started.")

    async with s3_storage.setup():
        yield

    logger.info("Shutting down — stopping reapers and destroying all sandboxes...")
    await idle_reaper.stop()
    await heartbeat_reaper.stop()
    await abort_listener.stop()
    await sandbox_manager.suspend_all()
    flush_opik_traces()
    logger.info("Shutdown complete.")


app = FastAPI(
    title="BuildApp Swagger",
    version="0.1.0",
    lifespan=lifespan,
    docs_url=None,
    openapi_tags=[{"name": "maintenance"}],
)


@app.get("/health")
@app.get("/api/health")
async def health_check() -> dict[str, str]:
    """Health check endpoint for Docker/K8s."""
    return {"status": "ok", "version": "0.1.0", "time": datetime.now(UTC).isoformat()}


# CORS — allow all origins in development
# TODO: limit CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Authenticated HTTP routes
auth_routes = APIRouter(dependencies=[Depends(validate_token)])
auth_routes.include_router(projects.router)
auth_routes.include_router(files.router)
auth_routes.include_router(uploads.router)
auth_routes.include_router(preview.router)
auth_routes.include_router(export.router)
auth_routes.include_router(publish.router)
auth_routes.include_router(data_source_api.router)
auth_routes.include_router(project_data_sources_api.router)
auth_routes.include_router(chat.http_router)
auth_routes.include_router(client_config.router)
auth_routes.include_router(iaagent.router)
auth_routes.include_router(members.router)
auth_routes.include_router(directory.router)
auth_routes.include_router(admin.router)
auth_routes.include_router(bi_events.router)
app.include_router(auth_routes)

# Public HTTP routes
public_routes = APIRouter()
public_routes.include_router(models.router)
public_routes.include_router(shared.router)
public_routes.include_router(swagger_ui.router)
app.include_router(public_routes)

# Authenticated WS routes
ws_auth_routes = APIRouter(dependencies=[Depends(validate_ws_token)])
ws_auth_routes.include_router(chat.ws_router)
ws_auth_routes.include_router(terminal.router)
ws_auth_routes.include_router(server_log.router)
ws_auth_routes.include_router(errors.router)
app.include_router(ws_auth_routes)
