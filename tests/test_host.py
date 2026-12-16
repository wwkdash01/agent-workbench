"""New host, real ES256/PG/HTTP MCP. Only the IdP and inference peer are fixtures."""
from contextlib import contextmanager
import hashlib
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote
from uuid import uuid4

import httpx
import jwt
from cryptography.hazmat.primitives import serialization as ser
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from test_identity import IdP, config, db
from workbench.main import create_app

@contextmanager
def peer(tmp_path, monkeypatch, retrieve=None):
    calls = []
    key = ec.generate_private_key(ec.SECP256R1())
    token = secrets.token_urlsafe(36)
    mcp_token = secrets.token_urlsafe(36)
    class Peer(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def do_POST(self):
            assert self.path == "/v1/agents/front/runs"
            assert self.headers["Authorization"] == "Bearer " + token
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            claims = jwt.decode(self.headers["X-User-Assertion"], key.public_key(), algorithms=["ES256"],
                                issuer="app",audience="dios")
            ids = {k:body[k] for k in ("threadId","runId")}
            assert (claims["thread_id"],claims["run_id"]) == tuple(ids.values())
            assert claims["sub"] == "user-a" and claims["agent_id"] == "front"
            assert body["protocolVersion"] == "1.0"
            calls.append((body, claims))
            mid = str(uuid4())
            events = [dict(type="RUN_STARTED",**ids)]
            if retrieve and body["context"]:
                args = json.loads(body["context"][0]["value"])
                result = retrieve(args,mcp_token)
                call = str(uuid4())
                events += [dict(type="TOOL_CALL_START",toolCallId=call,toolCallName="get_review"),
                           dict(type="TOOL_CALL_ARGS",toolCallId=call,delta=json.dumps(args)),
                           dict(type="TOOL_CALL_END",toolCallId=call),
                           dict(type="TOOL_CALL_RESULT",toolCallId=call,messageId=str(uuid4()),content=result,role="tool")]
            events += [dict(type="TEXT_MESSAGE_START",messageId=mid,role="assistant"),
                       dict(type="TEXT_MESSAGE_CONTENT",messageId=mid,delta=f"Checked {len(calls)}"),
                       dict(type="TEXT_MESSAGE_END",messageId=mid), dict(type="RUN_FINISHED",**ids)]
            self.send_response(200)
            self.send_header("Content-Type","text/event-stream")
            self.end_headers()
            for event in events:
                self.wfile.write(("data: "+json.dumps(event)+"\n\n").encode())

    with ThreadingHTTPServer(("127.0.0.1",0), Peer) as http:
        pem = tmp_path / "test.pem"
        pem.write_bytes(key.private_bytes(ser.Encoding.PEM,ser.PrivateFormat.PKCS8,ser.NoEncryption()))
        path = tmp_path / "host.json"
        path.write_text(json.dumps(dict(
            dios=dict(app_id="app",agent_id="front",issuer="app",audience="dios",kid="1",
                      url="http://127.0.0.1:"+str(http.server_port),app_token=token,private_key_file=str(pem)),
            review_token_hashes={"user-a":hashlib.sha256(mcp_token.encode()).hexdigest()},
            connections_enabled=True)))
        monkeypatch.setenv("WORKBENCH_RUNTIME_CONFIG",str(path))
        worker = threading.Thread(target=http.serve_forever,daemon=True)
        worker.start()
        try:
            yield calls, mcp_token
        finally:
            http.shutdown()
            worker.join()


def test_restart_and_reference(config,tmp_path,monkeypatch):
    idp = IdP(config)
    def open_host():
        return TestClient(create_app(config,httpx.MockTransport(idp)),base_url=config.site,follow_redirects=False)
    def login(c):
        assert c.get(idp.begin(c)).status_code == 303
    thread=str(uuid4())
    review=dict(id=str(uuid4()),title="A01",focus="quality")
    origin={"Origin":config.site}
    ref=quote(json.dumps(dict(objectId=review["id"],view="review",revision=1)))
    path="/api/workbench/runtime/agent/default/"
    def turn():
        return dict(threadId=thread,runId=str(uuid4()),messages=[dict(id=str(uuid4()),role="user",content="核查")])
    with peer(tmp_path,monkeypatch) as (calls,token):
        with open_host() as c:
            assert c.post(path+"run",json=turn()).status_code==401
            login(c)
            assert c.post(path+"run",json=turn()).status_code==403
            for _ in range(2):
                assert c.post("/api/reviews",headers=origin,json=review).json()==review
            assert c.post("/api/reviews",headers=origin,json=dict(review,title="B")).status_code==409
            assert c.get("/api/reviews/"+review['id']).json()==review
            rpc=dict(id=1,jsonrpc="2.0",method="tools/call",params=dict(name="get_review",arguments={"id":review["id"]}))
            assert c.post("/mcp",json=rpc).status_code==403
            auth={"Authorization":"Bearer "+token,"Accept":"application/json, text/event-stream"}
            result=c.post("/mcp",headers=auth,json=rpc)
            assert json.loads(result.json()["result"]["content"][0]["text"])==review
            first=turn()
            headers={**origin,"X-Workbench-Reference":ref,"X-Workbench-Follow":"non1:"+str(uuid4())}
            assert c.post(path+"run",json=first,headers=headers).status_code == 409
            assert not calls
            del headers["X-Workbench-Follow"]
            assert "Checked 1" in c.post(path+"run",json=first,headers=headers).text
            assert "follow" not in calls[0][1]  # stale clients cannot select a page
            assert calls[0][0]["context"]
        with open_host() as c:
            login(c)
            assert "Checked 1" in c.post(path+"connect",json=dict(threadId=thread),headers=origin).text
            assert "Checked 2" in c.post(path+"run",json=turn(),headers=origin).text
            assert not calls[1][0]["context"] and "follow" not in calls[1][1]
            assert [m["role"] for m in calls[1][0]["messages"]]==["user","assistant","user"]
            idp.account["id"]="user-b"
            login(c)
            assert c.get("/api/reviews/"+review["id"]).status_code==404
            assert c.post(path+"run",json=turn(),headers=headers).status_code==404
            assert c.post(path+"connect",json=dict(threadId=thread),headers=origin).status_code==404
            assert c.post(path+"stop/"+thread,json=dict(runId=first["runId"]),headers=origin).status_code==404
            assert len(calls)==2
