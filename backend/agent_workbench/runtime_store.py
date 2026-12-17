"""PostgreSQL arbitration for the embedded runtime. Never retry a dispatch."""

import asyncio
from functools import wraps
from uuid import uuid4

from fastapi import HTTPException
from psycopg2.extras import Json
from sqlalchemy import text
from sqlalchemy.engine import Engine


def transaction(method):
    """Keep a single worker thread and connection for each short transaction."""
    @wraps(method)
    async def wrapped(self, *args, **kwargs):
        def execute():
            with self.engine.begin() as conn:
                def query(sql, **params):
                    return conn.execute(text(sql), params)
                return method(self, query, *args, **kwargs)

        result = await asyncio.to_thread(execute)
        # Commit any lazy expiry before returning a conflict.
        if isinstance(result, HTTPException):
            raise result
        return result

    return wrapped


class RuntimeStore:
    def __init__(self, engine: Engine, lease_seconds=30):
        self.engine = engine
        self.lease_seconds = lease_seconds

    @transaction
    def initialize(self, query):
        query("SELECT pg_advisory_xact_lock(330501)")
        query("""
            CREATE TABLE IF NOT EXISTS wb_threads (
                id text PRIMARY KEY, owner_id text NOT NULL, messages jsonb NOT NULL DEFAULT '[]',
                state jsonb NOT NULL DEFAULT '{}', updated_at timestamptz NOT NULL DEFAULT now()
            );
            CREATE INDEX IF NOT EXISTS wb_threads_owner ON wb_threads(owner_id,updated_at DESC);
            CREATE TABLE IF NOT EXISTS wb_turns (
                seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                thread_id text NOT NULL REFERENCES wb_threads(id), run_id text NOT NULL,
                prompt jsonb NOT NULL, events jsonb, created_at timestamptz NOT NULL DEFAULT now(),
                UNIQUE(thread_id,run_id)
            );
            ALTER TABLE wb_threads ADD COLUMN IF NOT EXISTS title text;
            ALTER TABLE wb_threads ADD COLUMN IF NOT EXISTS archived boolean NOT NULL DEFAULT false;
            ALTER TABLE wb_turns ADD COLUMN IF NOT EXISTS reference_snapshot jsonb NOT NULL DEFAULT '[]';
            CREATE TABLE IF NOT EXISTS wb_runtime_leases (
                thread_id text PRIMARY KEY REFERENCES wb_threads(id),
                turn_id bigint UNIQUE NOT NULL REFERENCES wb_turns(seq), expires timestamptz NOT NULL
            );
            CREATE TABLE IF NOT EXISTS wb_runtime_events (
                turn_id bigint REFERENCES wb_turns(seq),
                seq bigint GENERATED ALWAYS AS IDENTITY, event jsonb NOT NULL,
                PRIMARY KEY(turn_id,seq)
            );
            CREATE TABLE IF NOT EXISTS wb_runtime_stops (
                turn_id bigint PRIMARY KEY REFERENCES wb_turns(seq),
                token text NOT NULL, expires timestamptz NOT NULL, status integer
            )
        """)

    def _lock(self, query, thread):
        # Always acquire the thread row first. A (thread,run) can never be reused.
        query("SELECT 1 FROM wb_threads WHERE id=:t FOR UPDATE", t=thread)
        return self._active(query, thread)

    def _active(self, query, thread):
        turn = query("""
            SELECT seq, run_id, prompt, expires <= clock_timestamp() AS expired
            FROM wb_runtime_leases l JOIN wb_turns ON turn_id=seq WHERE l.thread_id=:t
        """, t=thread).first()
        if turn and turn.expired:
            self._commit(query, thread, turn, {"type": "RUN_ERROR", "message": "运行已中断，请检查执行结果。"})
            return None
        return turn

    def _commit(self, query, thread, turn, end, messages=None, state=None):
        query("""
            UPDATE wb_turns SET events=(
                SELECT COALESCE(jsonb_agg(event ORDER BY seq),'[]'::jsonb) FROM wb_runtime_events
                WHERE turn_id=:id
            ) || CAST(:terminal AS jsonb) WHERE seq=:id
        """, id=turn.seq, terminal=Json([end]))
        if messages is None:
            fallback = turn.prompt if isinstance(turn.prompt, list) else [turn.prompt]
            query("""UPDATE wb_threads SET messages=messages || CAST(:prompt AS jsonb),
                     updated_at=now() WHERE id=:t""", prompt=Json(fallback), t=thread)
        else:
            query("""UPDATE wb_threads SET messages=:messages,state=:state,updated_at=now()
                     WHERE id=:t""", messages=Json(messages), state=Json(state), t=thread)
        query("DELETE FROM wb_runtime_events WHERE turn_id=:id", id=turn.seq)
        query("DELETE FROM wb_runtime_leases WHERE turn_id=:id", id=turn.seq)

    @staticmethod
    def _snapshot(query, owner, thread):
        row = query("SELECT owner_id,messages,state FROM wb_threads WHERE id=:t", t=thread).first()
        if row and row.owner_id != owner:
            raise HTTPException(404)
        return row

    @transaction
    def start(self, query, owner, thread, run, prompt, context):
        query("INSERT INTO wb_threads(id,owner_id) VALUES(:t,:o) ON CONFLICT DO NOTHING",
              t=thread, o=owner)
        active = self._lock(query, thread)
        row = self._snapshot(query, owner, thread)
        # A browser turn stores one prompt. A trusted turn stores only its
        # new inputs so even lease expiry cannot duplicate existing history.
        if isinstance(prompt, list):
            fresh = {}
            seen = {message["id"] for message in row.messages}
            for message in prompt:
                if message["id"] not in seen:
                    fresh.setdefault(message["id"], message)
            prompt = list(fresh.values())
            mid = None
        else:
            mid = prompt["id"]
        if active or (mid is not None and any(m.get("id") == mid for m in row.messages)):
            return HTTPException(409)
        turn = query("""
            INSERT INTO wb_turns(thread_id,run_id,prompt,reference_snapshot)
            SELECT :t,:r,:prompt,:ctx WHERE NOT EXISTS (
                SELECT 1 FROM wb_turns WHERE thread_id=:t AND prompt->>'id'=:mid
            ) ON CONFLICT DO NOTHING RETURNING seq
        """, t=thread, r=run, prompt=Json(prompt), ctx=Json(context), mid=mid).scalar()
        if turn is None:
            return HTTPException(409)
        query("""INSERT INTO wb_runtime_leases(thread_id,turn_id,expires)
                 VALUES(:t,:id,clock_timestamp()+make_interval(secs => :ttl))""",
              t=thread, id=turn, ttl=self.lease_seconds)
        return row.messages, row.state

    @transaction
    def successful(self, query, owner, thread):
        return set(query("""
            SELECT prompt->>'id' FROM wb_turns JOIN wb_threads ON id=thread_id
            WHERE thread_id=:t AND owner_id=:o AND events->-1->>'type'='RUN_FINISHED'
              AND COALESCE(events->-1->'outcome'->>'type','success')='success'
        """, t=thread, o=owner).scalars())

    @transaction
    def history(self, query, owner, thread, *, replay=False):
        active = self._lock(query, thread)
        row = self._snapshot(query, owner, thread)
        if not row:
            return [], {}, None
        run = active.run_id if active else None
        if not replay:
            return row.messages, row.state, run
        events = query("""SELECT events FROM wb_turns WHERE thread_id=:t
                          AND events IS NOT NULL ORDER BY seq""", t=thread).scalars()
        return [event for turn in events for event in turn], row.state, run

    @transaction
    def connect(self, query, owner, thread):
        # A missing thread can be created concurrently. Return immediately if
        # there was no row to lock, avoiding a snapshot without its active run.
        if not query("SELECT 1 FROM wb_threads WHERE id=:t FOR UPDATE", t=thread).first():
            return None
        active = self._active(query, thread)
        row = self._snapshot(query, owner, thread)
        if active:
            return row.messages + [active.prompt], row.state, active.run_id
        # A process may have died while no subscriber was present. Annotate
        # only the UI snapshot, keeping stored history and start() unchanged.
        if row.messages and row.messages[-1].get("role") == "user":
            last = query("""
                SELECT seq, prompt->>'id' AS mid, events->-1->>'type' AS terminal
                FROM wb_turns WHERE thread_id=:t ORDER BY seq DESC LIMIT 1
            """, t=thread).first()
            if last and last.terminal == "RUN_ERROR" and last.mid == row.messages[-1].get("id"):
                notice = {"role": "assistant", "id": f"runtime/interrupted/{last.seq}",
                          "content": "本轮执行已中断，请先核实执行结果，再决定是否重试。"}
                return row.messages + [notice], row.state, None
        return row.messages, row.state, None

    @transaction
    def heartbeat(self, query, thread, run):
        turn = self._lock(query, thread)
        if not turn or turn.run_id != run:
            return False
        query("""UPDATE wb_runtime_leases SET expires=clock_timestamp()+make_interval(secs => :ttl)
                 WHERE turn_id=:id""", ttl=self.lease_seconds, id=turn.seq)
        return True

    @transaction
    def append(self, query, thread, run, event):
        if event["type"] in ("RUN_FINISHED", "RUN_ERROR"):
            raise ValueError("Use finish for terminal events")
        turn = self._lock(query, thread)
        if not turn or turn.run_id != run:
            return HTTPException(409)
        query("INSERT INTO wb_runtime_events(turn_id,event) VALUES(:id,:event)",
              id=turn.seq, event=Json(event))

    @transaction
    def finish(self, query, thread, run, end, messages=None, state=None):
        turn = self._lock(query, thread)
        if not turn or turn.run_id != run:
            return HTTPException(409)
        if end["type"] not in ("RUN_FINISHED", "RUN_ERROR"):
            raise ValueError("Expected a terminal event")
        if not isinstance(turn.prompt, list) and (end["type"] == "RUN_ERROR" or
                (end.get("outcome") or {}).get("type", "success") != "success"):
            messages = None
        self._commit(query, thread, turn, end, messages, state)

    @transaction
    def _read(self, query, owner, thread, run, cursor, offset):
        self._lock(query, thread)
        turn = query("""SELECT seq, events FROM wb_turns JOIN wb_threads ON thread_id=id
                        WHERE thread_id=:t AND run_id=:r AND owner_id=:o""",
                     t=thread, r=run, o=owner).first()
        if not turn:
            raise HTTPException(404)
        # finish atomically compacts the live log. Continue at the event count
        # already delivered, even when the subscriber missed the entire run.
        if turn.events is not None:
            return turn.events[offset:], cursor, True
        rows = query("""SELECT seq,event FROM wb_runtime_events WHERE turn_id=:id
                        AND seq>:cursor ORDER BY seq LIMIT 128""", id=turn.seq, cursor=cursor).all()
        return [r.event for r in rows], rows[-1].seq if rows else cursor, False

    async def subscribe(self, owner, thread, run):
        cursor = offset = 0
        while True:
            events, cursor, done = await self._read(owner, thread, run, cursor, offset)
            for event in events:
                yield event
            offset += len(events)
            if done:
                return
            if not events:
                await asyncio.sleep(0.1)

    @transaction
    def _claim(self, query, owner, thread, run, token, waiting):
        turn = self._lock(query, thread)
        row = query("""
            SELECT t.seq,s.status,s.expires>clock_timestamp() AS busy FROM wb_turns t
            JOIN wb_threads ON id=thread_id LEFT JOIN wb_runtime_stops s ON s.turn_id=t.seq
            WHERE thread_id=:t AND owner_id=:o AND run_id=:r
        """, t=thread, o=owner, r=run).first()
        if not row or (not waiting and (not turn or turn.seq != row.seq)):
            return HTTPException(404)
        if row.status is not None:
            return None, row.status
        if row.busy:
            return None, None
        if not turn or turn.seq != row.seq:
            return HTTPException(404)
        query("""
            INSERT INTO wb_runtime_stops(turn_id,token,expires)
            VALUES(:id,:token,clock_timestamp()+interval '30 seconds')
            ON CONFLICT(turn_id) DO UPDATE SET token=excluded.token,expires=excluded.expires
        """, id=row.seq, token=token)
        return row.seq, None

    @transaction
    def _settle(self, query, turn, token, status):
        if status in (200, 202):
            query("UPDATE wb_runtime_stops SET status=:status WHERE turn_id=:id AND token=:token",
                  status=status, id=turn, token=token)
        else:
            query("DELETE FROM wb_runtime_stops WHERE turn_id=:id AND token=:token", id=turn, token=token)

    async def stop(self, owner, thread, run, cancel):
        token = uuid4().hex
        waiting = False
        while True:
            turn, status = await self._claim(owner, thread, run, token, waiting)
            if status is not None:
                return status
            if turn is not None:
                try:
                    status = await cancel(owner, thread, run)
                    return status
                finally:
                    await self._settle(turn, token, status)
            waiting = True
            await asyncio.sleep(0.1)

    @transaction
    def directory(self, query, owner, limit, offset, archived):
        rows = query("""
            SELECT id,COALESCE(title,(SELECT left(prompt->>'content',64) FROM wb_turns
                WHERE thread_id=wb_threads.id ORDER BY seq LIMIT 1),'新会话') AS title,updated_at
            FROM wb_threads WHERE owner_id=:o AND archived=:a AND id NOT LIKE 'runner/%' ORDER BY updated_at DESC,id
            LIMIT :n OFFSET :skip
        """, o=owner, a=archived, n=limit+1, skip=offset).mappings().all()
        return {"items": [dict(row) for row in rows[:limit]], "more": len(rows) > limit}

    @transaction
    def change(self, query, owner, thread, patch):
        active = self._lock(query, thread)
        if not self._snapshot(query, owner, thread):
            return 404
        if active:
            return 409
        if set(patch) == {"archived"} and isinstance(patch["archived"], bool):
            query("UPDATE wb_threads SET archived=:a WHERE id=:t", a=patch["archived"], t=thread)
        elif set(patch) == {"title"} and isinstance(patch["title"], str):
            title = patch["title"].strip()
            if not 0 < len(title) <= 100 or "\0" in title:
                return 400
            query("UPDATE wb_threads SET title=:name WHERE id=:t", name=title, t=thread)
        else:
            return 400
        return 200
