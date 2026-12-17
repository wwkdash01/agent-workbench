"""Starter API. Downstream code injects current_user and adds business permissions."""
import asyncio
import re
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import users, example, deployment, diagnostics
from .identity import begin, exchange, eligible, recheck, renew, revoke

WEB = Path(__file__).resolve().parent.parent / "frontend/dist"


def current_user(request: Request):
    config = request.app.state.config
    raw = request.cookies.get(request.app.state.sid)
    user = users.current(config.dsn, raw)
    if not user or user["issuer"] != config.issuer:
        raise HTTPException(401, "请先登录")
    try:
        user["display_name"] = eligible(request.app.state.hqit, config, user["sub"])
        client = request.app.state.hqit
        tokens = users.session_credentials(config.dsn, raw, user["id"], lambda t: renew(client, config, t))
        if not tokens:
            raise HTTPException(401, "统一登录已失效")
        recheck(client, user["sub"], tokens)
    except HTTPException as exc:
        if exc.status_code in (401, 403):
            users.logout(config.dsn, raw)
        raise
    return user


def create_app(config=None, transport=None):
    cfg, runtime, checks = deployment.load(config)
    secure = cfg.site.startswith("https://")
    prefix = "__Host-" if secure else ""
    sid = prefix + "workbench_session"

    @asynccontextmanager
    async def lifespan(app):
        users.initialize(cfg.dsn)
        example.initialize(cfg.dsn)
        with httpx.Client(base_url=cfg.issuer, timeout=5, trust_env=False, transport=transport) as client:
            app.state.hqit = client
            try:
                yield
            finally:
                if engine is not None:
                    engine.dispose()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.config, app.state.sid = cfg, sid

    engine = None
    diagnostics.register(app, cfg, runtime, checks, current_user)
    resolve = example.register(app, cfg, current_user, runtime.get("review_token_hashes"))
    if runtime:
        from sqlalchemy import create_engine
        from agent_workbench.routes import install
        from psycopg.conninfo import conninfo_to_dict
        engine = create_engine("postgresql+psycopg2://", connect_args=conninfo_to_dict(cfg.dsn))
        async def authorize_inbox(user, work, references):
            return await example.authorize_inbox(cfg.dsn, user, work, references)

        async def recipient(source, work_id, references):
            try:
                await asyncio.to_thread(eligible, app.state.hqit, cfg, source)
            except HTTPException as exc:
                if exc.status_code == 403:
                    return None
                raise
            return source

        install(app, inbox_authorize=authorize_inbox, inbox_recipient=recipient,
                current_user=current_user, origin=cfg.site,
                config=runtime, engine=engine, resolve=resolve)

    @app.middleware("http")
    async def headers(request, call_next):
        response = await call_next(request)
        response.headers.update({
            "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        })
        return response

    @app.get("/auth/login")
    def login(next: str = "/workspace"):
        if next not in {"/", "/workspace"}:
            raise HTTPException(400, "不支持的返回地址")
        url, state, cookie = begin(cfg, next)
        response = RedirectResponse(url, 303)
        response.set_cookie(prefix + "login_" + state, cookie, max_age=300,
                            httponly=True, secure=secure, samesite="lax")
        return response

    @app.get("/auth/callback")
    def callback(request: Request, state: str = "", code: str = ""):
        if not re.fullmatch("[A-Za-z0-9_-]{43}", state):
            raise HTTPException(401, "无效登录请求")
        cookie_name = prefix + "login_" + state
        attempt = users.consume(cfg.dsn, state, request.cookies.get(cookie_name, ""))
        if not attempt or not code or request.query_params.get("error"):
            raise HTTPException(401, "登录过期或未完成")
        try:
            sub, tokens = exchange(app.state.hqit, cfg, code, attempt)
            name = eligible(app.state.hqit, cfg, sub)
        except HTTPException as exc:
            users.logout(cfg.dsn, request.cookies.get(sid))
            response = RedirectResponse("/?error=" + str(exc.status_code), 303)
            response.delete_cookie(sid, secure=secure)
        else:
            raw = users.login(cfg.dsn, cfg.issuer, sub, name, previous=request.cookies.get(sid), tokens=tokens)
            response = RedirectResponse(attempt["destination"], 303)
            response.set_cookie(sid, raw, max_age=3600, httponly=True, secure=secure, samesite="lax")
        response.delete_cookie(cookie_name, secure=secure)
        return response

    @app.post("/auth/logout")
    def logout(request: Request):
        if request.headers.get("origin") != cfg.site:
            raise HTTPException(403, "请求来源无效")
        raw = request.cookies.get(sid)
        user = users.current(cfg.dsn, raw)
        pending = None
        if user and user["issuer"] == cfg.issuer:
            pending = users.session_credentials(cfg.dsn, raw, user["id"])
        users.logout(cfg.dsn, raw)
        if pending:
            revoke(app.state.hqit, cfg, pending)
        response = JSONResponse({"signed_out": True})
        response.delete_cookie(sid, secure=secure)
        return response

    @app.get("/api/features")
    def features(user=Depends(current_user)):
        return {"assistant": bool(runtime), "check": bool(checks.get("group"))}

    @app.get("/api/me")
    def me(user=Depends(current_user)):
        return {"id": user["id"], "display_name": user["display_name"]}

    @app.get("/api/restricted")
    def restricted(user=Depends(current_user)):
        # A real application supplies its own domain authorization here.
        raise HTTPException(403, "当前账号未获得该业务权限")

    @app.get("/")
    @app.get("/workspace")
    @app.get("/workbench/{page:path}")
    @app.get("/workspace/{page:path}")
    @app.get("/example")
    def index():
        return FileResponse(WEB / "index.html")

    app.mount("/assets", StaticFiles(directory=WEB / "assets", check_dir=False))
    return app
