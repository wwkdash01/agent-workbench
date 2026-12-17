"""Compose-only local preview. Never load identity, platform credentials or a host database."""
import asyncio
import json
import os
from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import uuid4

import psycopg
from fastapi import FastAPI
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from psycopg.conninfo import conninfo_to_dict
from sqlalchemy import create_engine
from starlette.middleware.trustedhost import TrustedHostMiddleware

from agent_workbench.routes import install
from . import example, users
from .main import WEB

DSN = "postgresql://preview:local-preview-only@db/workbench_demo"


class PreviewAgent:
    def __init__(self):
        self.active = {}

    async def run(self, subject, data):
        key = (subject, data["threadId"], data["runId"])
        stopped = self.active[key] = asyncio.Event()
        try:
            async for event in self.respond(data):
                if stopped.is_set():
                    yield dict(type="RUN_ERROR", message="本轮演示已停止")
                    return
                yield event
        finally:
            self.active.pop(key, None)

    async def respond(self, data):
        ids = {k: data[k] for k in ("threadId", "runId")}
        yield dict(type="RUN_STARTED", **ids)
        text = "这是本地演示。请在右侧保存核查单，点击「引用到对话」，再向我发送一条消息。我会根据单据中的核查重点生成一份示例清单。"
        if data["context"]:
            key = json.loads(data["context"][0]["value"])["id"]
            async with await psycopg.AsyncConnection.connect(DSN) as db:
                cur = await db.execute(
                    """SELECT title, focus FROM example_review r JOIN app_user u ON u.id=r.owner
                       WHERE u.issuer='local' AND u.sub=%s AND r.id=%s""", ("preview", key))
                title, focus = await cur.fetchone()
            steps = ("核对送货单与采购单上的数量", "逐箱清点，单独登记破损件", "记录实收差额，附上签收凭证") if focus == "quantity" else (
                "核对产品型号与技术规格", "检查外观和出厂检验报告", "登记异常并附上现场照片")
            text = "已读取 **" + title + "**。建议按以下顺序核查。\n\n" + "\n".join(
                f"{i}. {step}" for i, step in enumerate(steps, 1))
            text += "\n\n以上是本地示例清单，尚未派发工作。"
        mid = str(uuid4())
        yield dict(type="TEXT_MESSAGE_START", messageId=mid, role="assistant")
        for start in range(0, len(text), 8):
            await asyncio.sleep(0.045)
            yield dict(type="TEXT_MESSAGE_CONTENT", messageId=mid, delta=text[start:start+8])
        yield dict(type="TEXT_MESSAGE_END", messageId=mid)
        yield dict(type="RUN_FINISHED", **ids)

    async def cancel(self, subject, thread_id, run_id):
        stopped = self.active.get((subject, thread_id, run_id))
        if not stopped:
            return 404
        stopped.set()
        return 202


def create_app():
    site = f"http://127.0.0.1:{int(os.environ['PREVIEW_PORT'])}"
    engine = create_engine("postgresql+psycopg2://", connect_args=conninfo_to_dict(DSN))

    @asynccontextmanager
    async def lifespan(app):
        users.initialize(DSN)
        example.initialize(DSN)
        with psycopg.connect(DSN) as db:
            uid = db.execute("""INSERT INTO app_user(issuer,sub,display_name)
                VALUES ('local','preview','本地演示') ON CONFLICT(issuer,sub)
                DO UPDATE SET display_name=EXCLUDED.display_name RETURNING id""").fetchone()[0]
        app.state.user = dict(id=uid, sub="preview", display_name="本地演示", preview=True)
        try:
            yield
        finally:
            engine.dispose()

    app = FastAPI(lifespan=lifespan, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1"])

    @app.middleware("http")
    async def local_only(request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"
        return response

    @app.get("/api/me")
    def visitor():
        return app.state.user

    @app.get("/api/features")
    def features():
        return {"assistant": True}

    @app.get("/")
    def start():
        return RedirectResponse("/example")

    @app.get("/example")
    @app.get("/workbench/chat")
    def index():
        return FileResponse(WEB / "index.html")

    app.mount("/assets", StaticFiles(directory=WEB / "assets"))
    resolve = example.register(app, SimpleNamespace(dsn=DSN, site=site), visitor, None)
    install(app, current_user=visitor, origin=site, config={}, engine=engine,
            resolve=resolve, peer=PreviewAgent())
    return app
