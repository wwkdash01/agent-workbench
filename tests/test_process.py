"""A killed owner must not cause a second dispatch on reconnect."""
import asyncio
from multiprocessing import get_context

from fastapi import HTTPException
from psycopg.conninfo import conninfo_to_dict
from sqlalchemy import create_engine, text

from agent_workbench.runtime_store import RuntimeStore
from test_identity import db


def engine(dsn):
    return create_engine("postgresql+psycopg2://",connect_args=conninfo_to_dict(dsn))


def owner(dsn,started):
    async def execute():
        store=RuntimeStore(engine(dsn),lease_seconds=2)
        await store.initialize()
        await store.start("a","chat","one",dict(role="user",id="msg",content="review"),[])
        await store.append("chat","one",dict(type="RUN_STARTED"))
        started.set()
        await asyncio.sleep(60)
    asyncio.run(execute())


def test_process_loss(db):
    context=get_context("spawn")
    started=context.Event()
    worker=context.Process(target=owner,args=(db,started))
    db_engine=engine(db)
    store=RuntimeStore(db_engine)
    worker.start()
    try:
        assert started.wait(15)
        assert asyncio.run(store.connect("a","chat"))[2]=="one"
        worker.kill()
        worker.join(5)
        async def reconnect():
            for _ in range(55):
                messages,_,active=await store.connect("a","chat")
                if not active:
                    assert messages[-1]["id"].startswith("runtime/interrupted/")
                    return
                await asyncio.sleep(.1)
            raise AssertionError("lease not reclaimed")
        asyncio.run(reconnect())
        try:
            asyncio.run(store.start("a","chat","one",dict(role="user",id="msg",content="review"),[]))
        except HTTPException as exc:
            assert exc.status_code==409
        else:
            raise AssertionError("duplicate run accepted")
        with db_engine.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM wb_turns")).scalar_one()==1
            assert conn.execute(text("SELECT events->-1->>'type' FROM wb_turns")).scalar_one()=="RUN_ERROR"
    finally:
        if worker.is_alive():
            worker.kill()
        worker.join()
        db_engine.dispose()
