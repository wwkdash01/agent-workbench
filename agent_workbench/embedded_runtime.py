"""Host same-origin CopilotKit 1.92.1 SSE subset. Workers share the DB ledger."""
import asyncio
import json
import logging
import re
from base64 import urlsafe_b64decode
from contextlib import aclosing
from urllib.parse import parse_qsl

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, StreamingResponse

from .runtime_dios import DiOS, reduce_turn
from .runtime_runner import Runner
from .runtime_store import RuntimeStore

logger = logging.getLogger(__name__)
HEADERS = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
INFO = {
    "version": "1.92.1", "mode": "sse",
    "agents": {"default": {"name": "default", "description": "", "className": "HttpAgent"}},
    "audioFileTranscriptionEnabled": False, "a2uiEnabled": False,
    "openGenerativeUIEnabled": False, "telemetryDisabled": True, "suggestions": False,
    "threadEndpoints": {"list": False, "inspect": False, "mutations": False, "realtimeMetadata": False},
}


async def initialize(engine, config):
    runtime = EmbeddedRuntime(RuntimeStore(engine), DiOS(config["dios"]))
    await runtime.store.initialize()
    return runtime


def _complete(turn):
    if len(turn) < 2 or turn[-1]["role"] != "assistant" or turn[-1].get("toolCalls"):
        return False
    pending, seen = set(), set()
    for message in turn:
        if message["role"] == "tool":
            identifier = message.get("toolCallId")
            if identifier not in pending:
                return False
            pending.remove(identifier)
        else:
            if pending:
                return False
            for call in message.get("toolCalls") or []:
                identifier = call.get("id")
                if not identifier or identifier in seen:
                    return False
                pending.add(identifier)
                seen.add(identifier)
    return not pending


def closed_messages(messages, successful):
    """Existing Node snapshots can also contain drafts, failed and interrupted turns."""
    starts = [i for i, message in enumerate(messages) if message["role"] == "user"]
    result = []
    for start, stop in zip(starts, starts[1:] + [len(messages)]):
        turn = messages[start:stop]
        if turn[0]["id"] in successful and _complete(turn):
            result.extend(turn)
    return result


def _identifier(value, pattern=r"[a-zA-Z0-9_-]{1,256}"):
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise HTTPException(400)
    return value


def _prompt(messages):
    if not isinstance(messages, list) or not messages or not isinstance(messages[-1], dict):
        raise HTTPException(400)
    last = messages[-1]
    content = last.get("content")
    if (last.get("role") != "user" or not isinstance(content, str)
            or not content.strip() or "\0" in content):
        raise HTTPException(400)
    return {"role": "user", "id": _identifier(last.get("id"), r"[a-zA-Z0-9_.:-]{1,256}"),
            "content": content}


def _wire(event):
    return "data: " + json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n\n"


class EmbeddedRuntime:
    def __init__(self, store, dios):
        self.store = store
        self.dios = dios
        self.tasks = set()

    async def close(self):
        tasks = list(self.tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _execute(self, owner, thread, run, prior, state, prompt, context, follow):
        public = dict(threadId=thread, runId=run, state={}, messages=[prompt], tools=[], context=[])
        data = dict(public, protocolVersion="1.0", context=context, state=state)

        async def dispatch(payload, abort):
            successful = await self.store.successful(owner, thread)
            payload["messages"] = closed_messages(prior, successful) + [prompt]
            async with aclosing(self.dios.run(owner, payload, follow)) as stream:
                async for event in stream:
                    yield event

        try:
            await Runner(self.store, owner).execute(
                thread, data, prior, state, dispatch, asyncio.Event(), browser_input=public)
        except Exception as exc:
            # Never retry a dispatch. Subscribers will observe lease expiry.
            logger.error("Workbench commit failed (%s)", type(exc).__name__)

    def _stream(self, owner, thread, run, history=None):
        async def subscribe():
            if history:
                yield _wire({"type": "MESSAGES_SNAPSHOT", "messages": history[0]})
                yield _wire({"type": "STATE_SNAPSHOT", "snapshot": history[1]})
            if run:
                async for event in self.store.subscribe(owner, thread, run):
                    yield _wire(event)
        return StreamingResponse(subscribe(), media_type="text/event-stream", headers=HEADERS)

    async def _cancel(self, subject, thread, run):
        try:
            async with asyncio.timeout(24):
                # The browser can stop after our HTTP headers but before DiOS
                # commits this exact turn. Only retry a not-yet-registered stop.
                for delay in (0, .1, .2, .4, .8, 1.6):
                    await asyncio.sleep(delay)
                    status = await self.dios.cancel(subject, thread, run)
                    if status != 404:
                        return status
                return 404
        except Exception:
            return 502

    async def handle(self, path, request, subject, reference=None, follow=None):
        if not isinstance(subject, str) or not subject.strip():
            raise HTTPException(403)
        method = request.method
        if method == "GET" and path == "info":
            return JSONResponse(INFO, headers=HEADERS)
        if method == "GET" and path.startswith("threads?"):
            query = dict(parse_qsl(path.partition("?")[2]))
            page = await self.store.directory(subject, int(query["limit"]),
                                              int(query["offset"]), query["archived"] == "true")
            return JSONResponse(jsonable_encoder(page), headers=HEADERS)
        if method == "POST" and path.startswith("connections/"):
            _, audience, op = path.split("/")
            try:
                status, result = await self.dios.connection(subject, audience, op)
            except Exception:
                raise HTTPException(502, "平台连接不可用") from None
            return JSONResponse(result, status_code=status, headers=HEADERS)
        if method not in ("PATCH", "POST"):
            raise HTTPException(404)
        try:
            body = await request.json()
        except ValueError:
            raise HTTPException(400) from None
        if not isinstance(body, dict):
            raise HTTPException(400)
        if method == "PATCH" and path.startswith("threads/"):
            status = await self.store.change(subject, path.split("/")[1], body)
            return JSONResponse({"updated": status == 200}, status_code=status, headers=HEADERS)
        if path.startswith("agent/default/stop/"):
            thread = _identifier(path.split("/")[-1])
            run = _identifier(body.get("runId"))
            status = await self.store.stop(subject, thread, run, self._cancel)
            if status not in (200, 202):
                raise HTTPException(404 if status == 404 else 502)
            result = {"accepted": status == 202, "runId": run}
            if status == 200:
                result["settled"] = True
            return JSONResponse(result, status_code=status, headers=HEADERS)
        thread = _identifier(body.get("threadId"))
        if path == "agent/default/connect":
            history = await self.store.connect(subject, thread)
            return self._stream(subject, thread, history[2] if history else None, history)
        if path != "agent/default/run":
            raise HTTPException(404)
        run = _identifier(body.get("runId"))
        prompt = _prompt(body.get("messages"))
        context = json.loads(urlsafe_b64decode(reference)) if reference else []
        if follow:
            audience, call = follow.split(":")
            follow = {"audience": audience, "page_call": call}
        prior, state = await self.store.start(subject, thread, run, prompt, context)
        # The request owns only the subscription. A reload must never rerun a tool.
        task = asyncio.create_task(self._execute(subject, thread, run, prior, state,
                                                prompt, context, follow))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return self._stream(subject, thread, run)
