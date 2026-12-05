import io
from collections.abc import Iterator
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from flow44.ai.document_text_extraction import PPTX_TYPE, DocumentExtractionError, ExtractedText
from flow44.api.deps import get_project
from flow44.config import settings
from flow44.db.uploads import Upload, UploadKind
from flow44.main import app

client = TestClient(app)

PROJECT_ID = "proj-uploads"


@pytest.fixture
def storage() -> Iterator[MagicMock]:
    project = MagicMock()
    project.id = PROJECT_ID
    stored: dict[str, Any] = {}

    async def put_upload(key: str, body: bytes, content_type: str) -> None:
        stored["key"] = key
        stored["body"] = body

    s3 = MagicMock()
    s3.put_upload = AsyncMock(side_effect=put_upload)
    s3.stored = stored
    app.dependency_overrides[get_project] = lambda: project
    with (
        patch("flow44.api.uploads.s3_storage", s3),
        patch("flow44.api.uploads.save_upload", AsyncMock(side_effect=lambda u: u)),
    ):
        yield s3
    app.dependency_overrides.pop(get_project, None)


def _post(content: bytes, name: str, content_type: str, **params: Any) -> Any:
    return client.post(
        f"/api/uploads/{PROJECT_ID}/attachments",
        params={"name": name, **params},
        content=content,
        headers={"Content-Type": content_type},
    )


def test_attachment_upload_is_stored_under_its_own_key_and_measures_images(storage: MagicMock) -> None:
    out = io.BytesIO()
    Image.new("RGB", (80, 60)).save(out, format="PNG")
    png = out.getvalue()

    response = _post(png, "shot.png", "image/png")

    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "shot.png"
    assert body["content_type"] == "image/png"
    assert body["size_bytes"] == len(png)
    assert (body["width"], body["height"]) == (80, 60)
    assert storage.stored["key"] == f"projects/{PROJECT_ID}/uploads/{body['id']}"
    assert storage.stored["body"] == png


def test_an_image_that_cannot_be_measured_is_still_stored(storage: MagicMock) -> None:
    body = _post(b"\x89PNG", "shot.png", "image/png").json()

    assert (body["width"], body["height"]) == (None, None)
    assert storage.stored["body"] == b"\x89PNG"


def test_path_parts_are_stripped_from_the_name(storage: MagicMock) -> None:
    assert _post(b"x", "C:\\Users\\me\\notes.txt", "text/plain").json()["name"] == "notes.txt"


def test_content_type_falls_back_to_the_extension(storage: MagicMock) -> None:
    assert _post(b"a,b", "data.csv", "application/octet-stream").json()["content_type"] == "text/csv"


@pytest.mark.parametrize(
    ("name", "content_type"),
    [("page.html", "text/html"), ("logo.svg", "image/svg+xml"), ("App.ts", "video/mp2t"), ("app.js", "")],
)
def test_code_files_are_stored_as_plain_text(storage: MagicMock, name: str, content_type: str) -> None:
    response = _post(b"<script>alert(1)</script>", name, content_type or "application/octet-stream")

    assert response.status_code == 200
    assert response.json()["content_type"] == "text/plain"


@pytest.mark.parametrize(
    ("name", "content_type"),
    [("legacy.doc", "application/msword"), ("archive.zip", "application/zip"), ("page.html.exe", "text/html")],
)
def test_unsupported_types_are_refused(storage: MagicMock, name: str, content_type: str) -> None:
    assert _post(b"<script>", name, content_type).status_code == 415
    storage.put_upload.assert_not_awaited()


def test_oversized_attachment_is_refused(storage: MagicMock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "UPLOAD_MAX_ATTACHMENT_BYTES", 3)

    assert _post(b"a,b,c", "data.csv", "text/csv").status_code == 413


def test_images_have_a_stricter_limit(storage: MagicMock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "UPLOAD_MAX_IMAGE_BYTES", 3)

    response = _post(b"\x89PNG", "shot.png", "image/png")

    assert response.status_code == 413
    assert response.json()["detail"].startswith("Images are limited")
    assert _post(b"a,b,c", "data.csv", "text/csv").status_code == 200


def test_content_is_served_with_its_type_and_no_sniffing() -> None:
    upload = Upload(
        project_id=PROJECT_ID,
        kind=UploadKind.attachment,
        name="shot.png",
        s3_key="k",
        content_type="image/png",
        size_bytes=4,
        created_by="u",
    )
    project = MagicMock()
    project.id = PROJECT_ID
    s3 = MagicMock()
    s3.read_upload = AsyncMock(return_value=b"\x89PNG")
    app.dependency_overrides[get_project] = lambda: project
    try:
        with (
            patch("flow44.api.uploads.s3_storage", s3),
            patch("flow44.api.uploads.get_upload", AsyncMock(return_value=upload)),
        ):
            response = client.get(f"/api/uploads/{PROJECT_ID}/{upload.id}/content")
        with patch("flow44.api.uploads.get_upload", AsyncMock(return_value=None)):
            missing = client.get(f"/api/uploads/{PROJECT_ID}/nope/content")
    finally:
        app.dependency_overrides.pop(get_project, None)

    assert response.status_code == 200
    assert response.content == b"\x89PNG"
    assert response.headers["content-type"] == "image/png"
    assert response.headers["x-content-type-options"] == "nosniff"
    s3.read_upload.assert_awaited_once_with("k")
    assert missing.status_code == 404


def test_a_document_is_stored_with_its_extracted_text(storage: MagicMock) -> None:
    storage.put_extracted_text = AsyncMock()
    extracted = ExtractedText(text="Slide text", truncated=True)

    with patch("flow44.api.uploads.extract_text", return_value=extracted) as extract:
        response = _post(b"pptx-bytes", "deck.pptx", "application/octet-stream")

    body = response.json()
    assert response.status_code == 200
    assert body["content_type"] == PPTX_TYPE
    assert (body["text_truncated"], body["no_text"]) == (True, False)
    extract.assert_called_once()
    storage.put_extracted_text.assert_awaited_once_with(storage.stored["key"], "Slide text")


def test_a_document_without_text_is_flagged(storage: MagicMock) -> None:
    storage.put_extracted_text = AsyncMock()

    with patch("flow44.api.uploads.extract_text", return_value=ExtractedText(text="", truncated=False)):
        body = _post(b"scan", "scan.pdf", "application/pdf").json()

    assert body["no_text"] is True


def test_an_unreadable_document_is_rejected_and_not_stored(storage: MagicMock) -> None:
    with patch("flow44.api.uploads.extract_text", side_effect=DocumentExtractionError("password protected")):
        response = _post(b"locked", "locked.pdf", "application/pdf")

    assert response.status_code == 422
    assert "password protected" in response.json()["detail"]
    storage.put_upload.assert_not_awaited()


def test_plain_text_uploads_are_not_flagged(storage: MagicMock) -> None:
    body = _post(b"hi", "notes.txt", "text/plain").json()

    assert (body["text_truncated"], body["no_text"]) == (False, False)


def test_a_text_file_longer_than_the_model_limit_is_flagged(
    storage: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("flow44.api.uploads.MAX_ATTACHMENT_TEXT_CHARS", 3)

    assert _post(b"abcd", "long.txt", "text/plain").json()["text_truncated"] is True
    # Four bytes, but only two characters, so it fits.
    assert _post("éé".encode(), "short.txt", "text/plain").json()["text_truncated"] is False
