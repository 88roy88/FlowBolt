"""The Authorization header scheme must work on WebSocket routes and still show up in Swagger.

The stock APIKeyHeader only works on WebSocket routes from FastAPI 0.144.0 (pyproject pins that floor).
Uses a standalone app so conftest's dependency overrides on the real app can't mask regressions.
"""

from fastapi import FastAPI, WebSocket
from fastapi.testclient import TestClient

from flow44.api import deps

app = FastAPI()


@app.get("/http")
async def http_route(token: deps.TokenDep = None) -> dict[str, str | None]:
    return {"token": token}


@app.websocket("/ws")
async def ws_route(websocket: WebSocket, token: deps.TokenDep = None) -> None:
    await websocket.accept()
    await websocket.send_json({"token": token})
    await websocket.close()


client = TestClient(app)


def test_websocket_route_reads_authorization_header():
    with client.websocket_connect("ws://testserver/ws", headers={"Authorization": "Bearer abc"}) as ws:
        assert ws.receive_json() == {"token": "abc"}


def test_websocket_route_without_header():
    with client.websocket_connect("ws://testserver/ws") as ws:
        assert ws.receive_json() == {"token": None}


def test_http_route_reads_authorization_header():
    assert client.get("/http", headers={"Authorization": "Bearer abc"}).json() == {"token": "abc"}


def test_swagger_declares_authorization_security_scheme():
    schemes = client.get("/openapi.json").json()["components"]["securitySchemes"]
    assert {"type": "apiKey", "in": "header", "name": "Authorization"}.items() <= next(iter(schemes.values())).items()
