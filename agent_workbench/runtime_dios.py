"""Host signed AG-UI transport and reduction of the DiOS Service event subset."""
import base64
import json
import time
import uuid
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils

MAX_EVENT = 1024 * 1024


def _encode(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _part(data):
    return _encode(json.dumps(data, separators=(",", ":")).encode())


async def events(response):
    """Bound the unfinished SSE record as well as completed records."""
    buf = bytearray()
    parts = []
    size = 0
    async for block in response.aiter_bytes():
        buf.extend(block)
        while (split := buf.find(b"\n")) != -1:
            size += split + 1
            if size > MAX_EVENT:
                raise ValueError("event too large")
            line = bytes(buf[:split]).removesuffix(b"\r")
            del buf[:split + 1]
            if line.startswith(b"data:"):
                parts.append(line[5:].removeprefix(b" "))
            elif not line:
                size = 0
                if parts:
                    item = json.loads(b"\n".join(parts).decode())
                    parts.clear()
                    if not isinstance(item, dict) or not isinstance(item.get("type"), str):
                        raise ValueError("invalid event")
                    yield item
        if size + len(buf) > MAX_EVENT:
            raise ValueError("event too large")
    if parts or buf:
        raise ValueError("incomplete stream")


class DiOS:
    def __init__(self, config):
        self.cfg = dict(config)
        url = urlsplit(config["url"])
        local = url.hostname in {"127.0.0.1", "localhost", "::1"}
        if not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ValueError("invalid DiOS origin")
        if url.scheme != "https" and not (
            url.scheme == "http" and (local or config.get("allow_internal_http") is True)
        ):
            raise ValueError("HTTPS required")
        self.origin = f"{url.scheme}://{url.netloc}"
        self.agent = quote(config["agent_id"], safe="")
        self.url = f"{self.origin}/v1/agents/{self.agent}/runs"
        self.token = (Path(config["app_token_file"]).read_text().strip()
                      if config.get("app_token_file") else config["app_token"])
        self.key = serialization.load_pem_private_key(Path(config["private_key_file"]).read_bytes(), None)
        if not isinstance(self.key.curve, ec.SECP256R1) or not self.token or not all(
            config.get(k) for k in ("app_id", "agent_id", "issuer", "audience", "kid")
        ):
            raise ValueError("incomplete DiOS credentials")

    def _headers(self, subject, thread, run, *, action=None, follow=None):
        cfg = self.cfg
        now = int(time.time())
        claims = dict(iss=cfg["issuer"], aud=cfg["audience"], sub=subject,
                      app_id=cfg["app_id"], agent_id=cfg["agent_id"], thread_id=thread,
                      run_id=run, iat=now, exp=now+60, jti=str(uuid.uuid4()))
        if action:
            claims["action"] = action
        if follow:
            claims["follow"] = follow
        body = _part(dict(alg="ES256", kid=cfg["kid"], typ="JWT")) + "." + _part(claims)
        signature = self.key.sign(body.encode(), ec.ECDSA(hashes.SHA256()))
        raw = b"".join(i.to_bytes(32, "big") for i in utils.decode_dss_signature(signature))
        return {"Accept": "application/json" if action else "text/event-stream",
                "Authorization": "Bearer " + self.token, "X-User-Assertion": body + "." + _encode(raw)}

    async def run(self, subject, data, follow=None):
        headers = self._headers(subject, data["threadId"], data["runId"], follow=follow)
        async with httpx.AsyncClient(timeout=180, trust_env=False) as client:
            async with client.stream("POST", self.url, json=data, headers=headers) as res:
                res.raise_for_status()
                if res.headers.get("content-type", "").split(";")[0].strip() != "text/event-stream":
                    raise ValueError("expected SSE")
                started = False
                async for event in events(res):
                    if any(event.get(k, data[k]) != data[k] for k in ("threadId", "runId")):
                        raise ValueError("event identity mismatch")
                    if (event["type"] == "RUN_STARTED") == started:
                        raise ValueError("invalid run start")
                    started = True
                    yield event

    async def cancel(self, subject, thread_id, run_id):
        headers = self._headers(subject, thread_id, run_id, action="cancel")
        async with httpx.AsyncClient(timeout=20, trust_env=False) as client:
            res = await client.post(self.url+"/"+quote(run_id, safe="")+"/cancel",
                                    json={"threadId": thread_id}, headers=headers)
            return res.status_code

    async def connection(self, subject, audience, op):
        if audience not in ("non1", "dios") or op not in ("start", "status", "disconnect"):
            return 404, {}
        thread, run = str(uuid.uuid4()), str(uuid.uuid4())
        headers = self._headers(subject, thread, run, action=f"connection.{audience}.{op}")
        url = f"{self.origin}/v1/service-tools/connections/{self.agent}/{audience}/{op}"
        async with httpx.AsyncClient(timeout=30, trust_env=False) as client:
            res = await client.post(url, json=dict(thread_id=thread, run_id=run), headers=headers)
        if not res.is_success:
            return (res.status_code if res.status_code in (401,403,404,409) else 502), {}
        data = res.json()
        if type(data.get("connected")) is not bool:
            raise ValueError("invalid connection status")
        result = {"connected": data["connected"]}
        if op == "start" and data.get("authorization_url"):
            u = urlsplit(data["authorization_url"])
            if (u.username or u.password or "\\" in u.netloc
                    or f"{u.scheme}://{u.netloc}" not in self.cfg.get("authorization_origins", [])
                    or not (u.scheme == "https" or (u.scheme == "http" and u.hostname in ("127.0.0.1","localhost")))):
                raise ValueError("unregistered authorization origin")
            result["authorization_url"] = data["authorization_url"]
        return 200, result


def apply_state(prior_state, events):
    from .runtime_state import apply_state as reduce_state

    state = prior_state
    for event in events:
        state = reduce_state(state, event)
    return state


def reduce_turn(events):
    """Append only the current assistant and tool output. Never adopt echoed user input."""
    messages, texts, calls = [], {}, {}
    parent_calls = {}
    pending, open_text, open_args, used = set(), set(), set(), set()

    def add(mid, role, **fields):
        if not mid or mid in used:
            raise ValueError("duplicate message id")
        used.add(mid)
        msg = dict(id=mid, role=role, **fields)
        messages.append(msg)
        return msg

    for e in events:
        kind, mid, cid = e["type"], e.get("messageId"), e.get("toolCallId")
        if kind == "SUBAGENT_STARTED":
            parent_calls[e["subagentRunId"]] = e.get("parentToolCallId")
        elif kind == "TEXT_MESSAGE_START":
            if (pending and not e.get("subagentRunId")) or e.get("role", "assistant") != "assistant":
                raise ValueError("invalid assistant message")
            texts[mid] = add(mid, "assistant", content="")
            if e.get("subagentRunId"):
                texts[mid]["subagentRunId"] = e["subagentRunId"]
            open_text.add(mid)
        elif kind == "TEXT_MESSAGE_CONTENT":
            if mid not in open_text:
                raise ValueError("unknown text stream")
            texts[mid]["content"] += e["delta"]
        elif kind == "TEXT_MESSAGE_END":
            open_text.remove(mid)
        elif kind == "TOOL_CALL_START":
            if not cid or cid in calls:
                raise ValueError("duplicate tool id")
            parent = e.get("parentMessageId")
            if parent and parent in texts:
                msg = texts[parent]
                if messages[-1] is not msg:
                    raise ValueError("stale tool parent")
            elif not parent and messages and messages[-1].get("toolCalls"):
                msg = messages[-1]
            else:
                msg = add(parent or "assistant-"+cid, "assistant")
                texts[msg["id"]] = msg
            calls[cid] = dict(name=e["toolCallName"], arguments="")
            msg.setdefault("toolCalls", []).append(dict(id=cid, type="function", function=calls[cid]))
            pending.add(cid)
            open_args.add(cid)
        elif kind == "TOOL_CALL_ARGS":
            if cid not in open_args:
                raise ValueError("unknown tool")
            calls[cid]["arguments"] += e["delta"]
        elif kind == "TOOL_CALL_END":
            open_args.remove(cid)
        elif kind == "TOOL_CALL_RESULT":
            if cid in open_args:
                raise ValueError("premature result")
            pending.remove(cid)
            add(mid or "result-"+cid, "tool", toolCallId=cid, content=e["content"])
            # CopilotKit places the parent tool receipt before child-agent messages.
            for index, message in enumerate(messages):
                if parent_calls.get(message.get("subagentRunId")) == cid:
                    messages.insert(index, messages.pop())
                    break
    if pending or open_args or open_text:
        raise ValueError("open message or tool call")
    return messages
