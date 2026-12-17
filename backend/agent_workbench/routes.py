"""Same-origin browser surface. Hosts own authentication and reference resolution."""
import asyncio
import inspect
import re
import json
from base64 import urlsafe_b64encode
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from .embedded_runtime import initialize


def install(app, *, current_user, origin, config, engine, resolve=None, prefix="/api/workbench",
            inbox_authorize=None, inbox_recheck=None, inbox_recipient=None, peer=None):
    inbox = config.get("inbox")
    original = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(host):
        async with original(host) as state:
            runtime = await initialize(engine, config, peer=peer)
            host.state.workbench_runtime = runtime
            try:
                if inbox:
                    from .inbox import Inbox
                    service = Inbox(engine, runtime.dios, inbox, inbox_authorize, inbox_recipient)
                    async with service.serve():
                        host.state.workbench_inbox = service
                        yield state
                else:
                    yield state
            finally:
                await runtime.close()

    app.router.lifespan_context = lifespan
    connections = config.get("connections_enabled") is True

    def check(request: Request, user=Depends(current_user)):
        if request.method != "GET" and request.headers.get("origin") != origin:
            raise HTTPException(403)
        return user

    router = APIRouter(prefix=prefix)
    runtime = lambda: app.state.workbench_runtime

    @router.get("/capabilities")
    def capabilities(user=Depends(check)):
        return {"enabled": resolve is not None, "connections": connections, "inbox": bool(inbox)}

    @router.get("/threads")
    async def threads(request: Request, limit:int=Query(20,ge=1,le=100), offset:int=Query(0,ge=0),
                      archived:bool=False, user=Depends(check)):
        path=f"threads?limit={limit}&offset={offset}&archived={str(archived).lower()}"
        return await runtime().handle(path, request, user["sub"])

    @router.patch("/threads/{thread}")
    async def change(thread:str, request:Request, user=Depends(check)):
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,256}", thread):
            raise HTTPException(404)
        return await runtime().handle("threads/"+thread, request, user["sub"])

    @router.post("/connections/{audience}/{op}")
    async def connect(audience:Literal["non1","dios"], op:Literal["start","status","disconnect"],
                      request:Request, user=Depends(check)):
        if not connections:
            raise HTTPException(404)
        return await runtime().handle(f"connections/{audience}/{op}",request,user["sub"])

    @router.api_route("/runtime/{path:path}", methods=["GET","POST"])
    async def turn(path:str, request:Request, user=Depends(check)):
        if not re.fullmatch(r"info|agent/default/(run|connect|stop/[a-zA-Z0-9_-]+)",path):
            raise HTTPException(404)
        # Never silently turn an obsolete wait-for-page request into a direct write.
        if "x-workbench-follow" in request.headers or "x-gdw-follow" in request.headers:
            raise HTTPException(409, "Reload the client before starting a new turn")
        reference = None
        if path == "agent/default/run":
            raw = request.headers.get("X-Workbench-Reference")
            if raw:
                if not resolve:
                    raise HTTPException(403)
                context = await resolve(user, raw)
                reference = urlsafe_b64encode(json.dumps(context,ensure_ascii=False).encode()).decode()
        return await runtime().handle(path, request, user["sub"], reference)
    if inbox:
        from .inbox import register

        async def recheck(request):
            verify = inbox_recheck or current_user
            if inspect.iscoroutinefunction(verify):
                return await verify(request)
            return await asyncio.to_thread(verify, request)

        register(router, app, check, recheck)
    app.include_router(router)
