"""Run with a built frontend, isolated PG and an explicit Playwright installation."""
from dataclasses import replace
import json
import os
from pathlib import Path
import socket
import secrets
from fastapi import HTTPException
from fastapi.responses import HTMLResponse
from mcp.server import Server
from mcp.types import TextContent, Tool
from agent_workbench.mcp import mount_mcp
import subprocess
import threading
import time
import httpx
import pytest
import uvicorn
from test_host import peer
from test_identity import IdP, config, db
from workbench.main import create_app

@pytest.mark.skipif(not os.getenv("PLAYWRIGHT_MODULE"), reason="requires Chrome and Playwright")
@pytest.mark.parametrize("enabled",[True,False])
def test_browser(config,monkeypatch,tmp_path,enabled):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        site="http://127.0.0.1:"+str(sock.getsockname()[1])
        cfg=replace(config,site=site)
        idp=IdP(cfg)
        deliveries=[]
        def get(args,token):
            rpc=dict(id=1,jsonrpc="2.0",method="tools/call",params=dict(name="get_review",arguments=args))
            r=httpx.post(site+"/mcp",headers={"Authorization":"Bearer "+token,
                         "Accept":"application/json, text/event-stream"},json=rpc,trust_env=False)
            text=r.json()["result"]["content"][0]["text"]
            assert json.loads(text)["title"]=="A01"
            deliveries.append(args)
            return text
        with peer(tmp_path,monkeypatch,get) as (calls,_):
            if not enabled:
                monkeypatch.delenv("WORKBENCH_RUNTIME_CONFIG")
            monkeypatch.setenv("WORKBENCH_CHECK_GROUP",cfg.group)
            monkeypatch.setenv("WORKBENCH_CHECK_EMPLOYEE","demo")
            monkeypatch.setenv("WORKBENCH_CHECK_SAMPLE","example")
            async def check_connection(self,subject,audience,op):
                assert op=="status"
                return 200,dict(connected=True)
            monkeypatch.setattr("agent_workbench.runtime_dios.DiOS.connection",check_connection)
            app=create_app(cfg,httpx.MockTransport(idp))
            plain = enabled and os.getenv("CHECK_PLAIN_TAB") == "1"
            key = secrets.token_hex(32) if plain else ""
            if plain:
                # No JS, event receiver, or integration on the page.
                writes, reads = [], []
                @app.get("/workforce/work")
                def page():
                    reads.append(len(writes))
                    return HTMLResponse(f"<p>count={len(writes)}</p><input>")

                # Model a separately proxied site with its own frame policy.
                @app.middleware("http")
                async def proxy(request, call_next):
                    response = await call_next(request)
                    if request.url.path == "/workforce/work":
                        response.headers["Content-Security-Policy"] = "frame-ancestors 'self'"
                    return response

                server = Server("plain")

                def authenticate(header):
                    if header != "Bearer " + key:
                        raise HTTPException(403)

                @server.list_tools()
                async def listing():
                    return [Tool(name="record", description="record one item",
                                 inputSchema={"type":"object","additionalProperties":False})]

                @server.call_tool()
                async def call(name, arguments):
                    assert name == "record" and not arguments
                    writes.append(1)
                    return [TextContent(type="text", text="saved")]

                mount_mcp(app, server, authenticate, "/plain-mcp")
            s=uvicorn.Server(uvicorn.Config(app,log_level="warning",access_log=False))
            worker=threading.Thread(target=s.run,kwargs={"sockets":[sock]},daemon=True)
            worker.start()
            try:
                for _ in range(100):
                    if s.started: break
                    time.sleep(.04)
                assert s.started
                with httpx.Client(base_url=site,trust_env=False) as http:
                    assert http.get(idp.begin(http)).status_code==303
                    session=http.cookies[app.state.sid]
                subprocess.run(["node",str(Path(__file__).with_name("host.browser.mjs"))],check=True,timeout=60,
                    input=json.dumps(dict(site=site,session=session,enabled=enabled,key=key)),text=True,
                    env={k:v for k,v in os.environ.items() if k in ("PATH","HOME","TMPDIR","PLAYWRIGHT_MODULE")})
                if plain:
                    assert reads == [0, 1] and writes == [1]
                if enabled:
                    assert len(calls)==2 and len(deliveries)==1
                    assert not calls[1][0]["context"]
                    assert [m["role"] for m in calls[1][0]["messages"]]==["user","assistant","tool","assistant","user"]
                else:
                    assert not calls and not deliveries
            finally:
                s.should_exit=True
                worker.join(8)
