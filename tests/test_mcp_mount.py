from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from mcp.server.lowlevel import Server
import mcp.types as types
import pytest

from agent_workbench.mcp import mount_mcp


def make_server():
    server = Server("test")

    @server.list_tools()
    async def list_tools():
        return [types.Tool(name="ping", description="ping", inputSchema={"type": "object"})]

    @server.call_tool()
    async def call_tool(name, arguments):
        assert name == "ping"
        return [types.TextContent(type="text", text="pong")]

    return server


INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-03-26",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "1"},
    },
}
MCP_HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
}


@pytest.fixture
def host():
    events = []

    @asynccontextmanager
    async def lifespan(app):
        events.append("enter")
        try:
            yield
        finally:
            events.append("exit")

    app = FastAPI(lifespan=lifespan)

    @app.get("/health")
    def health():
        return {"ok": True}

    calls = []
    principal = object()

    def authenticate(header):
        calls.append(header)
        if header != "Bearer good":
            raise HTTPException(401, headers={"WWW-Authenticate": "Bearer"})
        return principal

    mount_mcp(app, make_server(), authenticate)
    return app, events, calls


def test_host_lifespan_and_initialize(host):
    app, events, calls = host
    with TestClient(app) as client:
        assert events == ["enter"]
        assert client.get("/health").json() == {"ok": True}
        res = client.post(
            "/mcp",
            headers={**MCP_HEADERS, "Authorization": "Bearer good"},
            json=INITIALIZE,
        )
        assert res.status_code == 200
        assert res.json()["result"]["serverInfo"]["name"] == "test"
        assert calls == ["Bearer good"]
    assert events == ["enter", "exit"]


def test_native_methods_without_redirect(host):
    app, _, _ = host
    with TestClient(app, follow_redirects=False) as client:
        headers = {**MCP_HEADERS, "Authorization": "Bearer bad"}
        res = client.request("GET", "/mcp", headers=headers)
        assert res.status_code == 401
        res = client.request("DELETE", "/mcp", headers=headers)
        assert res.status_code == 401
        res = client.post("/mcp/", headers=headers, json=INITIALIZE)
        assert res.status_code == 404
        res = client.get("/mcp/", headers=headers)
        assert res.status_code == 404


def test_origin_rejected(host):
    app, _, calls = host
    with TestClient(app) as client:
        res = client.post(
            "/mcp",
            headers={**MCP_HEADERS, "Authorization": "Bearer good", "Origin": "https://evil.invalid"},
            json=INITIALIZE,
        )
        assert res.status_code == 403
        assert calls == []


def test_duplicate_authorization_rejected(host):
    app, _, calls = host
    with TestClient(app) as client:
        res = client.post(
            "/mcp",
            headers=[
                ("Accept", "application/json, text/event-stream"),
                ("Content-Type", "application/json"),
                ("Authorization", "Bearer good"),
                ("Authorization", "Bearer good"),
            ],
            json=INITIALIZE,
        )
        assert res.status_code == 403
        assert calls == []


def test_missing_authorization_rejected(host):
    app, _, calls = host
    with TestClient(app) as client:
        res = client.post("/mcp", headers=MCP_HEADERS, json=INITIALIZE)
        assert res.status_code == 403
        assert calls == []


def test_authentication_failure_not_called_before_reject(host):
    app, _, calls = host
    with TestClient(app) as client:
        res = client.post(
            "/mcp",
            headers={**MCP_HEADERS, "Authorization": "Bearer bad"},
            json=INITIALIZE,
        )
        assert res.status_code == 401
        assert res.headers["www-authenticate"] == "Bearer"
        assert calls == ["Bearer bad"]
