"""Small host-owned example. The shared kit knows nothing about reviews."""
from hashlib import sha256
from hmac import compare_digest
import json
from typing import Literal
from urllib.parse import unquote
from uuid import UUID

import psycopg
from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from .identity import eligible


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: UUID
    title: str = Field(min_length=1, max_length=120)
    focus: Literal["quality", "quantity"]


def initialize(dsn):
    with psycopg.connect(dsn) as db:
        db.execute("SELECT pg_advisory_xact_lock(1224061811)")
        db.execute("""CREATE TABLE IF NOT EXISTS example_review(
            owner bigint NOT NULL REFERENCES app_user(id), id uuid NOT NULL,
            title text NOT NULL, focus text NOT NULL, PRIMARY KEY(owner,id))""")


def register(app, cfg, current_user, tokens):
    def read(uid, key=None):
        with psycopg.connect(cfg.dsn) as db:
            q = "SELECT id,title,focus FROM example_review WHERE owner=%s AND id=%s"
            row = db.execute(q, (uid, key)).fetchone()
            if not row:
                raise HTTPException(404)
            return dict(id=str(row[0]), title=row[1], focus=row[2])

    @app.post("/api/reviews")
    def save(value: Review, request: Request, user=Depends(current_user)):
        if request.headers.get("origin") != cfg.site:
            raise HTTPException(403)
        with psycopg.connect(cfg.dsn) as db:
            db.execute("INSERT INTO example_review(owner,id,title,focus) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                       (user["id"], value.id, value.title, value.focus))
        result = read(user["id"], value.id)
        if result != value.model_dump(mode="json"):
            raise HTTPException(409)
        return result

    @app.get("/api/reviews/{key}")
    def get(key: UUID, user=Depends(current_user)):
        return read(user["id"], key)

    async def resolve(user, raw):
        try:
            data = json.loads(unquote(raw))
            if data["view"] != "review" or data["revision"] != 1:
                raise ValueError()
            key = UUID(data["objectId"])
        except (AttributeError, KeyError, ValueError, TypeError):
            raise HTTPException(400)
        record = await run_in_threadpool(read, user["id"], key)
        return [dict(description="当前所选核查单",value=json.dumps({"id":record["id"]}))]

    if tokens:
        from agent_workbench.mcp import mount_mcp
        from mcp.server import Server
        from mcp.types import TextContent, Tool
        server = Server("reviews")

        def authorize(header):
            scheme, _, token = header.partition(" ")
            digest = sha256(token.encode()).hexdigest()
            subjects = [sub for sub, expected in tokens.items() if compare_digest(expected, digest)]
            if scheme.lower() != "bearer" or len(token) < 32 or len(subjects) != 1:
                raise HTTPException(401)
            sub = subjects[0]
            try:
                eligible(app.state.hqit, cfg, sub)
            except Exception:
                raise HTTPException(403) from None
            with psycopg.connect(cfg.dsn) as db:
                row = db.execute("SELECT id FROM app_user WHERE issuer=%s AND sub=%s", (cfg.issuer, sub)).fetchone()
            if not row:
                raise HTTPException(403)
            return row[0]

        @server.list_tools()
        async def tools():
            return [Tool(name="get_review",description="读取当前用户的核查单",
                         inputSchema=dict(type="object", properties={"id":{"type":"string","format":"uuid"}},
                                          required=["id"],additionalProperties=False))]

        @server.call_tool()
        async def call(name, arguments):
            try:
                if name != "get_review":
                    raise ValueError()
                uid = await run_in_threadpool(authorize,server.request_context.request.headers.get("authorization",""))
                value = await run_in_threadpool(read,uid,UUID(arguments["id"]))
            except Exception:
                raise ValueError("REVIEW_UNAVAILABLE") from None
            return [TextContent(type="text",text=json.dumps(value,ensure_ascii=False))]

        mount_mcp(app, server, authorize)
    return resolve


async def authorize_inbox(dsn, user, work, references):
    """Recheck the selected review, when present, against its current owner."""
    if not references:
        return True
    try:
        key = UUID(json.loads(references[0]['value'])['id'])
    except (KeyError, ValueError, TypeError, AttributeError, IndexError):
        return False

    def owned():
        with psycopg.connect(dsn) as db:
            return bool(db.execute('SELECT 1 FROM example_review WHERE owner=%s AND id=%s',
                                   (user['id'], key)).fetchone())
    return await run_in_threadpool(owned)
