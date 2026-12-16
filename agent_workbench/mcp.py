"""Mount a stateless Streamable HTTP MCP server on a FastAPI application.

The host keeps its own lifespan and routes; only the MCP endpoint is added.
Authentication is independent of any host login and is delegated to a
synchronous callback receiving the single ``Authorization`` header value.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Callable

from fastapi import HTTPException
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.responses import Response
from starlette.routing import Route


def _block_trailing_slash(path: str) -> Route:
    async def not_found(request):
        return Response(status_code=404)

    return Route(
        path.rstrip("/") + "/",
        endpoint=not_found,
        methods=["GET", "POST", "DELETE", "PUT", "PATCH", "OPTIONS", "HEAD"],
    )


def mount_mcp(
    app,
    server,
    authenticate: Callable[[str], object],
    path: str = "/mcp",
):
    """Mount *server* at *path* on *app* without redirects.

    ``authenticate`` is called synchronously with the sole
    ``Authorization`` header value (``""`` if absent is never passed: a
    missing or duplicated header is rejected first). It must raise
    ``HTTPException`` to deny the request and may return normally to allow
    it. Requests carrying an ``Origin`` header are rejected.
    """
    manager = StreamableHTTPSessionManager(
        app=server,
        stateless=True,
        json_response=True,
    )

    class Endpoint:
        async def __call__(self, scope, receive, send):
            headers = Headers(scope=scope)
            if "origin" in headers or len(headers.getlist("authorization")) != 1:
                await Response(status_code=403)(scope, receive, send)
                return
            try:
                await run_in_threadpool(authenticate, headers["authorization"])
            except HTTPException as exc:
                await Response(status_code=exc.status_code, headers=exc.headers)(
                    scope, receive, send
                )
                return
            await manager.handle_request(scope, receive, send)

    endpoint = Endpoint()
    app.router.routes.append(
        Route(path, endpoint=endpoint, methods=["POST", "GET", "DELETE"])
    )
    app.router.routes.append(_block_trailing_slash(path))

    original_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(application):
        async with original_lifespan(application) as state:
            async with manager.run():
                yield state

    app.router.lifespan_context = lifespan
    return app
