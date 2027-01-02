"""Tests for which preview toolbar script the preview proxy adds to a page."""

from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from flow44.api.deps import get_project, get_user_permissions
from flow44.auth.permissions import Role, get_role_permissions
from flow44.db.project import Project
from flow44.main import app

client = TestClient(app)


@pytest.mark.parametrize(
    ("role", "readonly"),
    [(Role.viewer, True), (Role.publisher, True), (Role.editor, False), (Role.maintainer, False)],
)
def test_toolbar_is_readonly_without_write_permission(role, readonly):
    project = Project(id="proj-1", user_id="owner-1", name="App", created_at="2025-12-01T00:00:00+00:00")
    sandbox = MagicMock(port=5173, is_dev_server_running=MagicMock(return_value=True))
    upstream = httpx.Response(200, headers={"content-type": "text/html"}, content=b"<html><head></head></html>")
    app.dependency_overrides[get_project] = lambda: project
    app.dependency_overrides[get_user_permissions] = lambda: get_role_permissions(role)
    try:
        with (
            patch("flow44.api.preview.sandbox_manager.wake_sandbox", AsyncMock(return_value=sandbox)),
            patch("flow44.api.preview._proxy_client.request", AsyncMock(return_value=upstream)),
            patch("flow44.api.preview.record_page_view", AsyncMock()),
        ):
            html = client.get("/api/preview/proj-1/proxy/").text
    finally:
        app.dependency_overrides.pop(get_project, None)
        app.dependency_overrides.pop(get_user_permissions, None)

    assert html.count("/api/preview/preview_toolbar.js") == 1
    assert ("data-readonly" in html) is readonly
