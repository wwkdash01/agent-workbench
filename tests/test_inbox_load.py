"""Opt-in localhost ASGI/PG idle streams. No platform or production identities."""

import asyncio
import json
import os
import resource
import socket
import time
from types import SimpleNamespace

import httpx
import pytest
import uvicorn
from fastapi import FastAPI
from psycopg.conninfo import conninfo_to_dict
from sqlalchemy import create_engine, event

from agent_workbench.inbox import Inbox, register
from agent_workbench.runtime_store import RuntimeStore
from test_identity import db


@pytest.mark.skipif(os.getenv("INBOX_LOAD") != "1", reason="opt-in 1000 sockets for 60 seconds")
def test_idle(db, tmp_path):
    async def run():
        engine = create_engine("postgresql+psycopg2://", connect_args=conninfo_to_dict(db))
        await RuntimeStore(engine).initialize()
        token = tmp_path / "token"
        token.write_text("local-only")
        service = Inbox(
            engine,
            SimpleNamespace(cfg={"app_id": "test"}, token="other"),
            dict(url="http://localhost/api/v1", token_file=str(token)),
            None,
        )
        await service.store.initialize()
        with engine.begin() as conn:
            conn.exec_driver_sql("""
                INSERT INTO wb_threads(id,owner_id)
                  SELECT i::text,i::text FROM generate_series(0,999) i;
                INSERT INTO wb_turns(thread_id,run_id,prompt)
                  SELECT id,id,'{}' FROM wb_threads;
                INSERT INTO wb_inbox(app,subject,work_id,intent,version,recipient,pending)
                  SELECT 'test',owner_id,id,id,1,owner_id,NULL FROM wb_threads
            """)
        reads = 0

        async def work_api(row, path, **params):
            nonlocal reads
            reads += 1
            return dict(
                work_item=dict(
                    id=row.work_id,
                    specification=dict(title="history"),
                    version=row.version,
                    read_only=True,
                    round_number=1,
                    raw_state="confirmed",
                )
            )

        service.request = work_api
        queries = []
        event.listen(engine, "before_cursor_execute", lambda *args: queries.append(args[2]))
        app = FastAPI()
        app.state.workbench_inbox = service

        def check(index: str):
            return dict(sub=index)

        async def recheck(request):
            return check(request.query_params["index"])

        register(app, app, check, recheck)
        delivered, starts = {}, {}
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False, lifespan="off"))
        server_task = asyncio.create_task(server.serve(sockets=[sock]))
        notify = asyncio.create_task(service.notify())
        recovery = asyncio.create_task(service.recover())
        done = asyncio.Event()
        ready = set()
        while not server.started:
            await asyncio.sleep(0.01)
        url = "http://127.0.0.1:%d/inbox/events?index=" % sock.getsockname()[1]
        async with httpx.AsyncClient(
            limits=httpx.Limits(max_connections=1100), trust_env=False, timeout=90
        ) as c:

            async def watch(index):
                async with c.stream("GET", url + str(index)) as stream:
                    async for line in stream.aiter_lines():
                        if line.startswith("data:"):
                            if json.loads(line[5:])["type"] == "reset":
                                ready.add(index)
                            else:
                                assert index in starts and index not in delivered
                                delivered[index] = time.monotonic() - starts[index]
                        if done.is_set():
                            break

            clients = []
            try:
                for i in range(1000):
                    clients.append(asyncio.create_task(watch(i)))
                    if i % 50 == 49:
                        await asyncio.sleep(0.1)
                async with asyncio.timeout(45):
                    while len(ready) < 1000:
                        for task in clients:
                            if task.done():
                                task.result()
                        await asyncio.sleep(0.1)
                await asyncio.sleep(4)
                queries.clear()
                cpu = time.process_time()
                before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                await asyncio.sleep(60)
                print(
                    dict(
                        connected=len(service.watchers),
                        sql=len(queries),
                        revisions=sum("SELECT subject,revision" in q for q in queries),
                        pending_checks=sum("SELECT work_id FROM wb_inbox WHERE" in q for q in queries),
                        pool=engine.pool.size(),
                        idle=engine.pool.checkedin(),
                        reads=reads,
                        cpu_seconds=time.process_time() - cpu,
                        peak_before=before,
                        peak_after=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                    )
                )
                assert len(service.watchers) == 1000
                assert reads == 1000
                assert all(
                    "SELECT subject,revision" in query or "SELECT work_id FROM wb_inbox WHERE" in query
                    for query in queries
                )
                for i in range(100):
                    starts[i] = time.monotonic()
                    await service.store.ingest(
                        dict(
                            event_id=str(i),
                            digest="local",
                            subject=str(i),
                            work_id=str(i),
                            intent_id=str(i),
                            version=2,
                        )
                    )
                    await service.recheck(str(i), pending_only=True)
                    await asyncio.sleep(0.01)
                async with asyncio.timeout(10):
                    while len(delivered) < 100:
                        await asyncio.sleep(0.05)
                print(
                    dict(host_seconds_p95=sorted(delivered.values())[94], max_seconds=max(delivered.values()))
                )
                assert reads == 1100
                for task in clients:
                    assert not task.done()
            finally:
                done.set()
                for task in clients:
                    task.cancel()
                await asyncio.gather(*clients, return_exceptions=True)
                server.should_exit = True
                notify.cancel()
                recovery.cancel()
                await asyncio.gather(notify, recovery, return_exceptions=True)
                await server_task
                await service.client.aclose()
                engine.dispose()

    asyncio.run(run())
