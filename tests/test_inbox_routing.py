"""Application-only crash windows and recipient scope. No platform calls."""

import asyncio
import json
import os
import subprocess
from pathlib import Path
import sys
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException
from psycopg.conninfo import conninfo_to_dict
from sqlalchemy import create_engine

from agent_workbench.inbox import Inbox, event_digest
from agent_workbench.runtime_store import RuntimeStore
from test_identity import db


def test_recovery_and_assignment(db, tmp_path):
    engine = create_engine("postgresql+psycopg2://", connect_args=conninfo_to_dict(db))
    event = dict(event_id="one", work_id="work-1", intent_id="run", subject="a", version=4)
    event["digest"] = event_digest(event)
    token = tmp_path / "subscription"
    token.write_text("fixture")
    policy = {"recipient": "a", "allowed": True}
    calls = []

    async def choose(source, work, refs):
        assert (source, work, refs) == ("a", "work-1", ["private"])
        return policy["recipient"]

    async def authorize(user, work, refs):
        return policy["allowed"] and user["sub"] == policy["recipient"]

    def sign(claims):
        calls.append(claims)
        return "fixture"

    async def work_api(request):
        assert request.url.path == "/api/v1/work-items/work-1"
        return httpx.Response(
            200,
            json=dict(
                work_item=dict(
                    id="work-1",
                    version=4,
                    round_number=1,
                    raw_state="awaiting_confirmation",
                    read_only=policy.get("reader", False),
                    specification=dict(title="title"),
                    evidence=dict(artifacts=[]),
                )
            ),
        )

    async def run():
        await RuntimeStore(engine).initialize()
        service = Inbox(
            engine,
            SimpleNamespace(cfg=dict(app_id="app", issuer="issuer"), token="other", sign=sign),
            dict(url="http://localhost/api/v1", token_file=str(token)),
            authorize,
            choose,
        )
        store = service.store
        await store.initialize()
        # Exit the consuming process after the insert but before PostgreSQL COMMIT,
        # then after COMMIT before assignment/ACK. Credentials never enter argv.
        child = """
import sys,os,json,asyncio
from sqlalchemy import event,create_engine
from psycopg.conninfo import conninfo_to_dict
from agent_workbench.inbox_store import InboxStore
dsn,record,before=json.load(sys.stdin)
engine=create_engine('postgresql+psycopg2://',connect_args=conninfo_to_dict(dsn))
if before:
    event.listen(engine,'commit',lambda conn:os._exit(91))
assert asyncio.run(InboxStore(engine,'app').ingest(record))
os._exit(92)
"""
        for before in (True, False):
            result = subprocess.run(
                [sys.executable, "-c", child],
                text=True,
                input=json.dumps([db, event, before]),
                timeout=15,
                cwd=Path(__file__).resolve().parents[1] / 'backend',
                env={k: os.environ[k] for k in ("PATH", "HOME")},
            )
            assert result.returncode == (91 if before else 92)
            with engine.begin() as conn:
                for table in ("wb_inbox_events", "wb_inbox"):
                    assert conn.exec_driver_sql("SELECT count(*) FROM " + table).scalar() == int(not before)
        assert await store.due() == ["work-1"]
        for _ in range(100):
            assert await store.ingest(event)
        assert await service.recheck("work-1")
        assert (await store.source("work-1")).pending == "binding"
        assert not (await store.snapshot("a"))[0]
        with engine.begin() as conn:
            conn.exec_driver_sql("""INSERT INTO wb_threads(id,owner_id) VALUES ('secret-thread','a');
              INSERT INTO wb_turns(thread_id,run_id,prompt,reference_snapshot)
              VALUES ('secret-thread','run','{}','["private"]')""")
        assert await service.recheck("work-1")
        assert await store.ingest(dict(event, event_id="old", version=2))
        await service.client.aclose()
        async with httpx.AsyncClient(
            base_url="https://work.invalid/api/v1/", transport=httpx.MockTransport(work_api)
        ) as client:
            service.client = client
            a, b = dict(sub="a"), dict(sub="b")
            (first,) = (await service.snapshot(a))["items"]
            assert first["thread_id"] == "secret-thread" and first["version"] == 4
            assert calls[-1]["sub"] == "a" and "source_sub" not in calls[-1]
            await store.read("a", first["id"])
            assert not (await service.snapshot(b))["items"]
            policy["recipient"] = None
            await service.recheck("work-1")
            assert (await store.source("work-1")).pending == "unassigned"
            assert not (await service.snapshot(a))["items"]
            previous = await store.revisions(["a", "b"])
            policy.update(recipient="b", reader=True)
            await service.recheck("work-1")
            assert (await store.revisions(["a", "b"])) != previous
            (second,) = (await service.snapshot(b))["items"]
            assert second["thread_id"] is None and second["unread"] and not second["actions"]
            assert "private" not in str(second) and second["id"] != first["id"]
            assert calls[-1]["source_sub"] == "a" and calls[-1]["sub"] == "b"
            for user, item in [(a, first), (a, second), (b, first)]:
                with pytest.raises(HTTPException) as denied:
                    await service.find(user, item["id"])
                assert denied.value.status_code == 404
            policy["reader"] = False
            assert (await service.snapshot(b))["items"][0]["actions"] == ["confirm"]
            assert await service.revoke("b") == 1
            assert not (await service.snapshot(b))["items"]
            assert await service.recheck("work-1")
            policy["allowed"] = False
            assert not (await service.snapshot(b))["items"]
            assert (await store.source("work-1")).pending == "denied"
            assert not (await service.snapshot(a))["items"]

    try:
        asyncio.run(run())
    finally:
        engine.dispose()
