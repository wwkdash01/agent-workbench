"""Application inbox. Delivery rights never confer personal Work API rights."""

import asyncio
import hashlib
import json
import logging
import re
import ssl
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from fastapi import Depends, HTTPException, Request
from fastapi.responses import Response, StreamingResponse

from .inbox_store import InboxStore

log = logging.getLogger(__name__)
UNAVAILABLE = "暂时无法核实工作，请稍后刷新。"
UNKNOWN = "提交结果尚未核实，请查看原工作及回执，不要重复提交。"
MISSING = "事项不可见或已失效。"
STALE = "工作已变化，请刷新原工作核对。"


EXECUTION_MODES = ("independent", "delegated")
EXECUTION_ERRORS = ("DELEGATED_TOOL_UNSUPPORTED", "DELEGATED_TOOL_FAILED", "DELEGATED_TOOL_REQUIRED")


def fingerprint(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def event_digest(event):
    body = {key: value for key, value in event.items() if key != "digest"}
    raw = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def identifier(value):
    return isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_:-][a-zA-Z0-9_:.-]{0,255}", value)


def summary(item):
    return {
        k: v for k, v in item.items() if k not in ("question", "questions", "run_id", "decision", "evidence")
    }


def payload(action, body, item):
    if not isinstance(body, dict) or type(body.get("expected_version")) is not int:
        raise HTTPException(422, "请提供工作版本。")
    if action not in item["actions"] or body["expected_version"] != item["version"]:
        raise HTTPException(409, STALE)
    fields = {"reply": {"answer"}, "confirm": {"note", "decision"}, "rework": {"goal"}, "dispatch": set()}[
        action
    ]
    if set(body) != fields | {"expected_version"}:
        raise HTTPException(422, "请检查提交字段。")
    for name in fields:
        if (
            not isinstance(body[name], str)
            or not body[name].strip()
            or len(body[name]) > (8000 if name == "goal" else 4000)
        ):
            raise HTTPException(422, "请填写有效内容。")
    if action == "confirm" and body["decision"] not in ("accept", "reject"):
        raise HTTPException(422, "请选择通过或退回。")
    data = dict(body)
    if action == "dispatch":
        if item.get("execution_mode") not in EXECUTION_MODES:
            raise HTTPException(409, STALE)
        data["execution_mode"] = item["execution_mode"]
    if action in ("reply", "rework"):
        data["key"] = "inbox-" + item["id"][:56]
    if action == "reply":
        data["round_number"] = item["round_number"]
    return data


class Inbox:
    def __init__(self, engine, dios, cfg, authorize, recipient=None):
        self.dios = dios
        self.store = InboxStore(engine, dios.cfg["app_id"])
        self.authorize = authorize
        self.recipient = recipient
        self.watchers = {}
        self.owner = str(uuid4())
        self.slots = asyncio.Semaphore(8)
        url = urlsplit(cfg["url"])
        if (
            not url.hostname
            or url.username
            or url.password
            or url.fragment
            or url.query
            or not url.path.rstrip("/").endswith("/api/v1")
            or not (
                url.scheme == "https"
                or url.scheme == "http"
                and url.hostname in ("localhost", "127.0.0.1", "::1")
            )
        ):
            raise ValueError("inbox requires an HTTPS Work API base URL")
        self.token = Path(cfg["token_file"]).read_text().strip()
        if not self.token or self.token == dios.token:
            raise ValueError("separate inbox subscription credential required")
        verify = ssl.create_default_context(cafile=cfg.get("ca_file"))
        self.client = httpx.AsyncClient(
            base_url=cfg["url"].rstrip("/") + "/", trust_env=False, verify=verify, timeout=25
        )

    @asynccontextmanager
    async def serve(self):
        async with self.client:
            await self.store.initialize()
            tasks = [asyncio.create_task(fn()) for fn in (self.consume, self.notify, self.recover)]
            try:
                yield self
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                await self.store.lease(self.owner, release=True)

    async def select_recipient(self, source, work, references):
        if self.recipient is None:
            return source
        return await self.recipient(source, work, references)

    async def recheck(self, work_id, *, pending_only=False):
        """Server-side only. Re-evaluate policy and invalidate both sets of sessions."""
        row = await self.store.source(work_id)
        if not row or (pending_only and row.pending not in {"check", "binding", "retry"}):
            return False
        if not row.subject or not row.intent:
            return await self.store.assign(row, None, "source")
        if row.reference_snapshot is None:
            return await self.store.assign(row, None, "binding")
        try:
            recipient = await self.select_recipient(row.subject, row.work_id, row.reference_snapshot)
        except Exception as exc:
            log.warning("Recipient check unavailable (%s)", type(exc).__name__)
            return await self.store.assign(row, None, "retry")
        if not isinstance(recipient, str) or not recipient.strip() or len(recipient) > 512:
            return await self.store.assign(row, None, "unassigned")
        if recipient != row.subject and self.authorize is None:
            return await self.store.assign(row, None, "denied")
        return await self.store.assign(row, recipient, None)

    async def revoke(self, subject):
        """Call after committing a change to application membership."""
        return await self.store.revoke(subject)

    async def recover(self):
        while True:
            try:
                for work_id in await self.store.due():
                    await self.recheck(work_id, pending_only=True)
            except Exception as exc:
                log.warning("Recipient recovery pending (%s)", type(exc).__name__)
            await asyncio.sleep(1)

    async def consume(self):
        headers = {"Authorization": "Bearer " + self.token}
        delay = 1
        while True:
            try:
                if not await self.store.lease(self.owner):
                    await asyncio.sleep(5)
                    continue
                response = await self.client.get(
                    "work-changes", headers=headers, params={"wait_seconds": 15, "limit": 50}
                )
                items = response.raise_for_status().json()["items"]
                failed = False
                for event in items:
                    try:
                        if (
                            not identifier(event["work_id"])
                            or (event.get("intent_id") is not None and not identifier(event["intent_id"]))
                            or (
                                event.get("subject") is not None
                                and (not isinstance(event["subject"], str) or len(event["subject"]) > 512)
                            )
                            or type(event["version"]) is not int
                            or event["version"] < 1
                            or not all(
                                isinstance(event[k], str) and 0 < len(event[k]) <= 512
                                for k in ("event_id", "digest")
                            )
                            or event_digest(event) != event["digest"]
                            or not await self.store.ingest(event)
                        ):
                            failed = True
                            continue
                        await self.recheck(event["work_id"], pending_only=True)
                        receipt = {k: event[k] for k in ("event_id", "digest")}
                        ack = await self.client.post("work-changes/ack", headers=headers, json=receipt)
                        ack.raise_for_status()
                    except Exception as exc:
                        log.warning("Work event pending (%s)", type(exc).__name__)
                        failed = True
                if not failed:
                    delay = 1
                    if not items:
                        await asyncio.sleep(0.2)
                    continue
            except Exception as exc:
                log.warning("Work subscription unavailable (%s)", type(exc).__name__)
            await asyncio.sleep(delay)
            delay = min(30, 2 * delay)

    async def notify(self):
        # One indexed revision query per process, independent of tab count.
        while True:
            await asyncio.sleep(0.35)
            if self.watchers:
                try:
                    revisions = await self.store.revisions(list(self.watchers))
                    for subject, listeners in self.watchers.items():
                        for signal, previous in listeners.items():
                            if revisions.get(subject) != previous:
                                listeners[signal] = revisions.get(subject)
                                signal.set()
                except Exception as exc:
                    log.warning("Work change check unavailable (%s)", type(exc).__name__)

    def headers(self, row, method, path):
        cfg = self.dios.cfg
        now = int(time.time())
        claims = dict(
            iss=cfg["issuer"],
            app_id=cfg["app_id"],
            aud="non1",
            sub=row.subject,
            method=method,
            path="/api/v1/" + path,
            intent_id=row.intent,
            jti=str(uuid4()),
            iat=now,
            exp=now + 30,
        )
        if row.source_sub != row.subject:
            claims["source_sub"] = row.source_sub
        return {"Authorization": "Bearer " + self.dios.sign(claims)}

    async def artifact(self, user, item, artifact_id):
        row, info = await self.find(user, item)
        evidence = info["evidence"] or {}
        refs = [a for a in evidence.get("artifacts", []) if a.get("id") == artifact_id]
        if (
            not identifier(artifact_id)
            or len(refs) != 1
            or not info["run_id"]
            or evidence.get("run_id") != info["run_id"]
        ):
            raise HTTPException(404, MISSING)
        ref = refs[0]
        path = f"work-items/{row.work_id}/rounds/{info['round_number']}/artifacts/{artifact_id}"
        data = bytearray()
        try:
            async with self.client.stream("GET", path, headers=self.headers(row, "GET", path)) as reply:
                if reply.status_code in (401, 403, 404):
                    raise HTTPException(404, MISSING)
                if (
                    reply.raise_for_status().headers.get("content-type", "").split(";")[0]
                    != "application/octet-stream"
                ):
                    raise HTTPException(503, UNAVAILABLE)
                async for chunk in reply.aiter_bytes():
                    data.extend(chunk)
                    if len(data) > ref["size"]:
                        raise HTTPException(503, UNAVAILABLE)
        except httpx.HTTPError:
            raise HTTPException(503, UNAVAILABLE) from None
        if len(data) != ref["size"] or hashlib.sha256(data).hexdigest() != ref["digest"]:
            raise HTTPException(503, UNAVAILABLE)
        return bytes(data)

    async def request(self, row, path, body=None, **params):
        method = "POST" if body is not None else "GET"
        headers = self.headers(row, method, path)
        try:
            result = await self.client.request(method, path, params=params, headers=headers, json=body)
            if result.status_code in (401, 403, 404):
                raise HTTPException(404, MISSING)
            if result.status_code == 409:
                raise HTTPException(409, STALE)
            if result.status_code == 422:
                raise HTTPException(422, "请检查输入内容。")
            return result.raise_for_status().json()
        except (httpx.PoolTimeout, httpx.ConnectTimeout, httpx.ConnectError):
            # No request bytes were sent. Never classify read/write failures this way.
            if body is not None:
                raise HTTPException(424, "未连接到工作服务，请刷新核实后再手动提交。") from None
            raise HTTPException(503, UNAVAILABLE) from None
        except (ValueError, httpx.HTTPError):
            raise HTTPException(503, UNKNOWN if body is not None else UNAVAILABLE) from None

    async def detail(self, user, row, read, expanded=False):
        if user["sub"] != row.subject:
            raise HTTPException(404, MISSING)
        try:
            selected = await self.select_recipient(row.source_sub, row.work_id, row.reference_snapshot)
            if selected != row.subject:
                await self.recheck(row.work_id)
                raise HTTPException(404, MISSING)
            result = await self._detail(user, row, read, expanded)
        except HTTPException as exc:
            if exc.status_code in (403, 404):
                await self.store.assign(row, None, "denied")
                raise HTTPException(404, MISSING) from None
            raise
        if not await self.store.current(row):
            raise HTTPException(404, MISSING)
        return result

    async def _detail(self, user, row, read, expanded=False):
        async with self.slots:
            work = (await self.request(row, "work-items/" + row.work_id))["work_item"]
            if work["id"] != row.work_id or work["version"] < row.version:
                raise HTTPException(503, UNAVAILABLE)
            if self.authorize and not await self.authorize(user, work, row.reference_snapshot):
                raise HTTPException(404, MISSING)
            state, number = work["raw_state"], work["round_number"]
            mode = work.get("execution_mode")
            failure = work.get("execution_error")
            kind, action, question = "progress", None, None
            history = []
            if state == "running" or expanded:
                questions = await self.request(row, "questions", work_id=row.work_id, status="all")
                while expanded and len(questions["items"]) < questions.get("total", 0):
                    more = await self.request(
                        row, "questions", work_id=row.work_id, status="all", offset=len(questions["items"])
                    )
                    if not more["items"]:
                        raise HTTPException(409, STALE)
                    questions["items"].extend(more["items"])
                if any(q["work_id"] != row.work_id for q in questions["items"]):
                    raise HTTPException(503, UNAVAILABLE)
                history = [
                    {
                        key: q[key]
                        for key in (
                            "question_id",
                            "prompt",
                            "expires_at",
                            "status",
                            "receipt_id",
                            "runtime_state",
                            "round_number",
                        )
                        if key in q
                    }
                    for q in questions["items"]
                ]
            if state == "running":
                pairs = zip(questions["items"], history)
                for q, visible in sorted(pairs, key=lambda pair: pair[0]["status"] != "open"):
                    if q["work_id"] != row.work_id or q["round_number"] != number:
                        continue
                    question = visible
                    if q["status"] == "open":
                        if q["work_version"] != work["version"] or not identifier(q["question_id"]):
                            raise HTTPException(409, STALE)
                        kind, action = "question", "reply" if q["can_reply"] else None
                    elif q["status"] == "unconfirmed":
                        kind = "exception"
                    break
            elif state == "awaiting_confirmation" and work.get("evidence"):
                kind, action = "review", "confirm"
            elif state == "needs_revision":
                kind, action = "rework", "rework"
            elif state == "bound" and number > 1:
                kind, action = ("dispatch", "dispatch") if mode in EXECUTION_MODES else ("exception", None)
            elif state in ("execution_failed", "human_owned"):
                kind = "exception"
            key = fingerprint(row.app, row.source_sub, row.work_id)
            item = key[:24] + fingerprint(key, number, kind, (question or {}).get("question_id"))[:32]
            # Upstream may advance to unconfirmed or dispatching without a version
            # bump. Match the original reservation, never another question's key.
            original = item
            if question and question["status"] == "unconfirmed":
                original = key[:24] + fingerprint(key, number, "question", question["question_id"])[:32]
            elif state == "dispatching":
                original = key[:24] + fingerprint(key, number, "dispatch", None)[:32]
            submitting = (row.submissions or {}).get(original) == work["version"]
            if row.source_sub != row.subject:
                item += fingerprint(row.subject)[:24]
            evidence = work.get("evidence")
            if evidence:
                evidence = dict(
                    run_id=evidence.get("run_id"),
                    artifacts=[a for a in evidence.get("artifacts", []) if a.get("kind") == "result"],
                )
            return dict(
                submitting=submitting,
                execution_mode=mode if mode in EXECUTION_MODES else None,
                execution_error=failure if failure in EXECUTION_ERRORS else None,
                questions=history,
                agent=work.get("employee"),
                id=item,
                work_id=row.work_id,
                round_number=number,
                version=work["version"],
                title=work["specification"]["title"],
                thread_id=row.thread_id,
                status=state,
                kind=kind,
                unread=item not in read,
                actions=[action] if action and not submitting and work["read_only"] is False else [],
                updated_at=row.updated_at.isoformat(),
                question=question,
                run_id=work.get("run_id"),
                decision=work.get("decision"),
                evidence=evidence,
            )

    async def snapshot(self, user):
        rows, read = await self.store.snapshot(user["sub"])
        values = await asyncio.gather(*(self.detail(user, row, read) for row in rows), return_exceptions=True)
        items = []
        incomplete = False
        for value in values:
            if isinstance(value, HTTPException) and value.status_code == 404:
                continue
            if isinstance(value, BaseException):
                # Never let a broken item block another work's handling.
                incomplete = True
                log.warning("Work verification skipped (%s)", type(value).__name__)
                continue
            items.append(summary(value))
        if incomplete and not items:
            raise HTTPException(503, UNAVAILABLE)
        return dict(cursor=fingerprint(user["sub"], items), items=items, incomplete=incomplete)

    async def find(self, user, item, expanded=False):
        rows, read = await self.store.snapshot(user["sub"])
        for row in rows:
            if item.startswith(fingerprint(row.app, row.source_sub, row.work_id)[:24]):
                value = await self.detail(user, row, read, expanded)
                if item == value["id"]:
                    return row, value
        raise HTTPException(404, MISSING)

    async def stream(self, user, cursor, recheck):
        subject = user["sub"]
        revision = (await self.store.revisions([subject])).get(subject)
        listeners = self.watchers.setdefault(subject, {})
        signal = asyncio.Event()
        listeners[signal] = revision
        initial = True
        deadline = time.monotonic() + 60
        try:
            yield ": connected\n\n"
            while True:
                if not initial:
                    try:
                        await asyncio.wait_for(signal.wait(), timeout=15)
                    except asyncio.TimeoutError:
                        if time.monotonic() < deadline:
                            yield ": keepalive\n\n"
                            continue
                changed = signal.is_set()
                signal.clear()
                try:
                    if not initial:
                        user = await recheck()
                        if user["sub"] != subject:
                            return
                        deadline = time.monotonic() + 60
                        if not changed:
                            yield ": keepalive\n\n"
                            continue
                    latest = (await self.snapshot(user))["cursor"]
                except HTTPException as exc:
                    if exc.status_code == 403:
                        await self.revoke(subject)
                    return
                if latest != cursor:
                    cursor = latest
                    notice = dict(type="reset" if initial else "change", cursor=cursor)
                    yield "data: " + json.dumps(notice) + "\n\n"
                initial = False
        finally:
            listeners.pop(signal)
            if not listeners:
                del self.watchers[subject]

    async def submit(self, user, item, action, body):
        row, value = await self.find(user, item)
        if action == "read":
            await self.store.read(row.subject, item)
            return {"unread": False}
        data = payload(action, body, value)
        # A crash or lost response must not permit a second submission.
        if not await self.store.reserve(row, item[:56], value["version"], action):
            raise HTTPException(409, UNKNOWN)
        try:
            return await self.send(row, value, action, data)
        except HTTPException as exc:
            if exc.status_code in (404, 422, 424):
                await self.store.reserve(row, item[:56], value["version"], action, release=True)
            raise

    async def send(self, row, value, action, data):
        path = "work-items/" + row.work_id + "/"
        if action == "reply":
            qid = value["question"]["question_id"]
            receipt = await self.request(row, path + "questions/" + qid + "/reply", data)
            if (
                receipt.get("work_id") != row.work_id
                or receipt.get("round_number") != value["round_number"]
                or receipt.get("question_id") != qid
                or receipt.get("status") != "answered"
                or not receipt.get("receipt_id")
            ):
                raise HTTPException(503, UNKNOWN)
            return dict(
                work_id=row.work_id,
                round_number=value["round_number"],
                status="answered",
                version=receipt.get("work_version"),
                receipt_id=receipt["receipt_id"],
                runtime_state=receipt.get("runtime_state"),
            )
        work = (await self.request(row, path + action, data)).get("work_item") or {}
        if work.get("id") != row.work_id or work.get("round_number") != value["round_number"] + (
            action == "rework"
        ):
            raise HTTPException(503, UNKNOWN)
        return dict(
            work_id=row.work_id,
            round_number=work["round_number"],
            version=work["version"],
            status=work["raw_state"],
        )


def register(router, app, check, recheck):
    def inbox():
        return app.state.workbench_inbox

    @router.get("/inbox")
    async def snapshot(user=Depends(check)):
        return await inbox().snapshot(user)

    @router.get("/inbox/events")
    async def changes(request: Request, cursor: str = "", user=Depends(check)):
        return StreamingResponse(
            inbox().stream(user, cursor, lambda: recheck(request)),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    @router.get("/inbox/{item}")
    async def detail(item: str, user=Depends(check)):
        return (await inbox().find(user, item, expanded=True))[1]

    @router.get("/inbox/{item}/artifacts/{artifact_id}")
    async def artifact(item: str, artifact_id: str, user=Depends(check)):
        data = await inbox().artifact(user, item, artifact_id)
        return Response(
            data,
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": 'attachment; filename="result.bin"',
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @router.post("/inbox/{item}/{action}")
    async def submit(item: str, action: str, request: Request, user=Depends(check)):
        if action not in ("reply", "confirm", "rework", "dispatch", "read"):
            raise HTTPException(404, MISSING)
        try:
            body = await request.json()
        except ValueError:
            raise HTTPException(422, "请检查输入内容。") from None
        return await inbox().submit(user, item, action, body)
