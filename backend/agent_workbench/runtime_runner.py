"""Postgres-backed AG-UI runner. Trusted agents and browser projections share execution."""
import asyncio
import logging
from contextlib import aclosing
from copy import deepcopy

from fastapi import HTTPException

from .runtime_dios import apply_state, reduce_turn

logger = logging.getLogger(__name__)


def merge_messages(*groups):
    by_id = {}
    for messages in groups:
        for message in messages:
            by_id.setdefault(message["id"], message)
    return list(by_id.values())


class Runner:
    def __init__(self, store, owner):
        self.store = store
        self.owner = owner
        self.active = {}

    @staticmethod
    def _key(thread):
        # Slash is outside the browser thread-id alphabet. Never allow a
        # browser reconnect to hydrate privileged trusted agent input.
        return "runner/" + thread

    def run(self, data, agent):
        """Start independently of the subscriber. Agent accepts (input, abort_event)."""
        data = deepcopy(data)
        thread, run = data["threadId"], data["runId"]
        key = self._key(thread)
        if thread in self.active:
            raise HTTPException(409)
        abort = asyncio.Event()
        ready = asyncio.create_task(self.store.start(
            self.owner, key, run, data["messages"], data.get("context", [])))

        async def dispatch():
            try:
                prior, state = await ready
                await self.execute(key, data, prior, state, agent, abort)
            finally:
                self.active.pop(thread, None)

        task = asyncio.create_task(dispatch())
        self.active[thread] = abort, ready, task

        async def subscribe():
            try:
                await asyncio.shield(ready)
            except Exception:
                await asyncio.shield(task)
                raise
            async for event in self.store.subscribe(self.owner, key, run):
                yield event
            await asyncio.shield(task)

        return subscribe()

    def is_running(self, thread):
        return thread in self.active

    async def stop(self, thread):
        entry = self.active.get(thread)
        if not entry or entry[0].is_set():
            return False
        entry[0].set()
        return True

    async def snapshot(self, thread):
        return await self.store.history(self.owner, self._key(thread))

    async def connect(self, thread):
        entry = self.active.get(thread)
        if entry:
            await asyncio.shield(entry[1])
        key = self._key(thread)
        history, _, run = await self.store.history(self.owner, key, replay=True)
        for event in history:
            yield event
        if run:
            async for event in self.store.subscribe(self.owner, key, run):
                yield event

    async def _heartbeat(self, key, run):
        while True:
            await asyncio.sleep(5)
            if not await self.store.heartbeat(key, run):
                raise RuntimeError("Runtime lease lost")

    async def _collect(self, key, data, agent, abort, public_input, *, project):
        ids = dict(threadId=data["threadId"], runId=data["runId"])
        events, terminal = [], None
        try:
            async with aclosing(agent(deepcopy(data), abort)) as stream:
                async for event in stream:
                    kind = event["type"]
                    if terminal is not None:
                        raise ValueError("Event after terminal")
                    if kind in ("RUN_STARTED", "RUN_FINISHED", "RUN_ERROR"):
                        if any(event.get(k, v) != v for k, v in ids.items()):
                            raise ValueError("Unexpected run")
                    if kind == "RUN_STARTED" and (project or event.get("input") is None):
                        event = dict(event, input=public_input)
                    if kind in ("RUN_FINISHED", "RUN_ERROR"):
                        terminal = event
                    else:
                        await self.store.append(key, ids["runId"], event)
                        events.append(event)
        except asyncio.CancelledError:
            if not abort.is_set():
                raise
        if terminal is None:
            if not abort.is_set():
                raise ValueError("Missing terminal")
            if not events:
                start = dict(type="RUN_STARTED", input=public_input, **ids)
                await self.store.append(key, ids["runId"], start)
                events.append(start)
            terminal = dict(type="RUN_FINISHED", **ids)
            if data.get("protocolVersion") == "1.0":
                terminal["outcome"] = {"type": "cancelled"}
        return events, terminal

    async def execute(self, key, data, prior, state, agent, abort, *, browser_input=None):
        run = data["runId"]
        messages, snapshot = None, None
        try:
            async with asyncio.TaskGroup() as group:
                heartbeat = group.create_task(self._heartbeat(key, run))
                if browser_input is None:
                    seen = {m["id"] for m in prior}
                    public = dict(data, messages=[m for m in data["messages"] if m["id"] not in seen])
                else:
                    public = browser_input
                events, terminal = await self._collect(
                    key, data, agent, abort, public, project=browser_input is not None)
                inputs = next((e["input"] for e in events if e["type"] == "RUN_STARTED"), public)
                messages = merge_messages(prior, inputs["messages"])
                snapshot = state
                if (terminal["type"] == "RUN_FINISHED" and
                        (terminal.get("outcome") or {}).get("type", "success") == "success"):
                    messages = merge_messages(messages, reduce_turn(events))
                    snapshot = apply_state(inputs.get("state", state) if browser_input is None else state, events)
                heartbeat.cancel()
        except (Exception, asyncio.CancelledError) as exc:
            logger.warning("Workbench upstream interrupted (%s)", type(exc).__name__)
            terminal = {"type": "RUN_ERROR", "message": "助手执行中断，请核实本轮结果"}
            messages, snapshot = None, None
        await self.store.finish(key, run, terminal, messages, snapshot)
