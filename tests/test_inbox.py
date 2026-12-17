"""Real app, PostgreSQL and ES256. Remote identity, inference and work peers are fixtures."""

import asyncio
import hashlib
import json
import pytest
from fastapi import HTTPException
import secrets
import time
from uuid import uuid4

import httpx
import jwt
import psycopg
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from fastapi.testclient import TestClient

from agent_workbench.inbox import event_digest
from test_host import peer
from test_identity import IdP, config, db
from workbench.main import create_app


def test_inbox(config, tmp_path, monkeypatch):
    origin = {"Origin": config.site}
    thread, run = str(uuid4()), str(uuid4())
    work = dict(
        id="work-" + uuid4().hex,
        raw_state="running",
        round_number=1,
        read_only=False,
        version=4,
        specification={"title": "Review"},
        run_id="employee-run",
    )
    evt = dict(
        event_id="e1",
        subject="user-a",
        intent_id=run,
        work_id=work["id"],
        version=4,
        round_number=1,
        status="waiting_input",
        question_id="q1",
    )
    evt["digest"] = event_digest(evt)
    token = secrets.token_urlsafe()
    ack, writes, seen = [], [], set()
    revoked = False
    unavailable = False
    real_request = httpx.AsyncClient.request

    async def work_api(client, method, path, **kwargs):
        if client.base_url.host != "work.invalid":
            return await real_request(client, method, path, **kwargs)

        def response(data, status=200):
            return httpx.Response(status, json=data, request=httpx.Request(method, "https://work.invalid"))

        bearer = kwargs["headers"]["Authorization"].split()[1]
        if path.startswith("work-changes"):
            assert bearer == token
            if method == "POST":
                ack.append(kwargs["json"])
                return response({}, 503 if len(ack) == 1 else 200)
            if len(ack) < 2:
                return response(dict(items=[dict(evt, digest="invalid"), evt]))
            await asyncio.sleep(0.1)
            return response({"items": []})
        claims = jwt.decode(bearer, public, algorithms=["ES256"], issuer="app", audience="non1")
        assert claims["sub"] == "user-a" and claims["intent_id"] == run and claims["app_id"] == "app"
        assert claims["method"] == method and claims["path"] == "/api/v1/" + path
        assert claims["jti"] not in seen
        seen.add(claims["jti"])
        if revoked:
            return response({}, 403)
        if path == "questions":
            assert kwargs["params"] == dict(work_id=work["id"], status="all")
            return response(
                dict(
                    items=[
                        dict(
                            work_id=work["id"],
                            question_id="q1",
                            round_number=1,
                            work_version=4,
                            status="open",
                            can_reply=True,
                            prompt="How many?",
                        )
                    ]
                )
            )
        if method == "GET":
            return response(dict(work_item=work))
        data = kwargs["json"]
        if unavailable:
            raise httpx.ConnectError("fixture connect failed")
        writes.append((path, data))
        assert data["expected_version"] == work["version"]
        if path.endswith("/reply"):
            assert data["round_number"] == 1 and data["answer"] == "200"
            work.update(
                version=5,
                raw_state="awaiting_confirmation",
                evidence={
                    "run_id": work["run_id"],
                    "artifacts": [
                        dict(id="A", kind="result", size=2, digest=hashlib.sha256(b"OK").hexdigest()),
                        dict(id="trace", kind="log"),
                        dict(id="legacy"),
                    ],
                },
            )
            return response(
                dict(
                    work_id=work["id"],
                    question_id="q1",
                    round_number=1,
                    status="answered",
                    receipt_id="receipt",
                    work_version=5,
                    runtime_state="waiting_input",
                )
            )
        if path.endswith("/confirm"):
            assert data["decision"] == "reject"
            work.update(version=6, raw_state="needs_revision")
        elif path.endswith("/rework"):
            work.update(version=7, raw_state="bound", round_number=2, execution_mode="delegated")
        elif path.endswith("/dispatch"):
            assert data == {"expected_version": 7, "execution_mode": "delegated"}
            raise httpx.ReadTimeout("lost")
        return response(dict(work_item=work))

    monkeypatch.setattr(httpx.AsyncClient, "request", work_api)
    idp = IdP(config)
    base = "/api/workbench/inbox"
    with peer(tmp_path, monkeypatch):
        path = tmp_path / "host.json"
        public = load_pem_private_key((tmp_path / "test.pem").read_bytes(), None).public_key()
        secret = tmp_path / "inbox.secret"
        secret.write_text(token)
        path.write_text(
            json.dumps(
                dict(
                    json.loads(path.read_text()),
                    inbox=dict(url="https://work.invalid/workforce/api/v1", token_file=str(secret)),
                )
            )
        )

        def session():
            return TestClient(
                create_app(config, httpx.MockTransport(idp)), base_url=config.site, follow_redirects=False
            )

        with session() as c:
            for _ in range(70):
                if len(ack) == 2:
                    break
                time.sleep(0.05)
            assert ack == [dict(event_id="e1", digest=evt["digest"])] * 2
            assert c.get(base).status_code == 401
            assert c.get(idp.begin(c)).status_code == 303
            assert c.get(base).json()["items"] == [] and not seen
            store = c.app.state.workbench_inbox.store

            async def replay():
                for _ in range(100):
                    assert await store.ingest(evt)
                assert not await store.ingest(dict(evt, digest="conflict"))
                assert await store.ingest(dict(evt, event_id="older", version=1))
                assert not await store.lease("second-worker")
                assert not (await store.snapshot("other-user"))[0]

            c.portal.call(replay)
            with psycopg.connect(config.dsn) as conn:
                assert conn.execute("SELECT version FROM wb_inbox").fetchall() == [(4,)]
            turn = dict(threadId=thread, runId=run, messages=[dict(id="prompt", role="user", content="test")])
            assert (
                "Checked"
                in c.post("/api/workbench/runtime/agent/default/run", headers=origin, json=turn).text
            )
            for _ in range(50):
                items=c.get(base).json()["items"]
                if items:
                    break
                time.sleep(.1)
            (first,) = items
            assert first["kind"] == "question" and first["thread_id"] == thread
            assert first["actions"] == ["reply"] and first["unread"]
            url = base + "/" + first["id"]
            assert c.get(url).json()["question"]["prompt"] == "How many?"
            assert c.post(url + "/read", json={}).status_code == 403
            assert c.post(url + "/read", headers=origin, json={}).status_code == 200

        with session() as c:
            assert c.get(idp.begin(c)).status_code == 303
            assert not c.get(base).json()["items"][0]["unread"]
            service = c.app.state.workbench_inbox

            async def stream():
                user = dict(sub="user-a")

                async def recheck():
                    return user

                events = service.stream(user, "expired", recheck)
                assert (await anext(events)).startswith(":")
                reset = await anext(events)
                assert "reset" in reset and work["id"] not in reset
                await service.store.read("user-a", "another")
                work["read_only"] = True
                change = await asyncio.wait_for(anext(events), 3)
                assert "change" in change and "Review" not in change
                await events.aclose()

            c.portal.call(stream)
            assert not c.get(url).json()["actions"]
            answer = dict(answer="200", expected_version=4)
            assert c.post(url + "/reply", headers=origin, json=answer).status_code == 409
            work["read_only"] = False
            revoked = True
            assert c.get(base).json()["items"] == []
            assert c.post(url + "/reply", headers=origin, json=answer).status_code == 404
            assert not writes
            revoked = False
            assert c.portal.call(service.recheck,work["id"])
            result = c.post(url + "/reply", headers=origin, json=answer).json()
            assert result["receipt_id"] == "receipt" and result["runtime_state"] == "waiting_input"
            assert c.post(url + "/reply", headers=origin, json=answer).status_code == 404

            (review,) = c.get(base).json()["items"]
            blob = b"OK"

            async def binary(request):
                claims = jwt.decode(
                    request.headers["Authorization"].split()[1], public, algorithms=["ES256"], audience="non1"
                )
                assert claims["path"].endswith("/rounds/1/artifacts/A") and claims["method"] == "GET"
                return httpx.Response(200, content=blob, headers={"content-type": "application/octet-stream"})

            monkeypatch.setattr(service.client, "_transport", httpx.MockTransport(binary))
            assert c.portal.call(service.artifact, dict(sub="user-a"), review["id"], "A") == b"OK"
            download = c.get(base + "/" + review["id"] + "/artifacts/A")
            assert download.content == b"OK"
            for hidden in ("trace", "legacy"):
                assert c.get(base + "/" + review["id"] + "/artifacts/" + hidden).status_code == 404
            assert download.headers["content-disposition"].startswith("attachment")
            blob = b"XX"
            with pytest.raises(HTTPException) as exc:
                c.portal.call(service.artifact, dict(sub="user-a"), review["id"], "A")
            assert exc.value.status_code == 503

            def submit(action, **data):
                (item,) = c.get(base).json()["items"]
                assert item["actions"] == [action]
                return c.post(
                    base + "/" + item["id"] + "/" + action,
                    headers=origin,
                    json=dict(expected_version=item["version"], **data),
                )

            assert submit("confirm", decision="reject", note="revise").json()["status"] == "needs_revision"
            assert submit("rework", goal="new goal").json()["round_number"] == 2
            assert len(writes) == 3
            unavailable = True
            assert submit("dispatch").status_code == 424
            assert len(writes) == 3
            unavailable = False
            assert submit("dispatch").status_code == 503
            (pending,) = c.get(base).json()["items"]
            assert pending["submitting"] and not pending["actions"]
            assert (
                c.post(
                    base + "/" + pending["id"] + "/dispatch", headers=origin, json={"expected_version": 7}
                ).status_code
                == 409
            )
            assert len(writes) == 4
        with session() as c:
            assert c.get(idp.begin(c)).status_code == 303
            pending_url = base + "/" + pending["id"] + "/dispatch"
            assert c.post(pending_url, headers=origin, json={"expected_version": 7}).status_code == 409
            work.update(raw_state="dispatching")
            (current,) = c.get(base).json()["items"]
            assert current["submitting"] and not current["actions"]
            work.update(raw_state="running", version=8)
            (current,) = c.get(base).json()["items"]
            assert not current["submitting"] and not current["actions"]
            assert len(writes) == 4
            idp.account["active"] = False
            assert c.get(base).status_code in (401, 403)
