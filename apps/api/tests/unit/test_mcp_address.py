import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from fori_api.mcp import BearerChallenge, McpAddress

MODES = [("", "", ""), ("/api", "", "/api"), ("", "/api", ""), ("/api", "/api", "/api")]


@pytest.mark.parametrize(("server_root", "app_root", "prefix"), MODES)
def test_the_mcp_server_answers_behind_every_kind_of_prefix(
    server_root: str, app_root: str, prefix: str
) -> None:
    async def tools(request: Request) -> Response:
        return Response("ok")

    app = FastAPI()
    app.root_path = app_root
    server = McpAddress(Starlette(routes=[Route("/", tools, methods=["POST"])]))
    for path in ("/mcp", "/mcp/"):
        app.router.routes.append(Route(path, endpoint=server))
    with TestClient(app, root_path=server_root, follow_redirects=False) as client:
        assert client.post(f"{prefix}/mcp").text == "ok"
        assert client.post(f"{prefix}/mcp/").text == "ok"
        assert client.post(f"{prefix}/mcp/x").status_code == 404


@pytest.mark.parametrize(("server_root", "app_root", "prefix"), MODES)
def test_the_sign_in_hint_keeps_the_public_prefix(
    server_root: str, app_root: str, prefix: str
) -> None:
    app = FastAPI()
    app.root_path = app_root
    app.router.routes.append(Route("/mcp", endpoint=BearerChallenge(McpAddress(Starlette()))))
    with TestClient(app, root_path=server_root) as client:
        answer = client.post(f"{prefix}/mcp")
    assert answer.status_code == 401
    root = server_root or app_root
    assert f"http://testserver{root}/.well-known/" in answer.headers["www-authenticate"]
