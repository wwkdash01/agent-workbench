import json
from pathlib import Path
import subprocess
import sys

from fastapi.testclient import TestClient
import httpx
from agent_workbench.runtime_dios import DiOS
from test_host import peer
from test_identity import IdP, config, db
from workbench.main import create_app


def test_bundle_without_runtime(config, tmp_path, monkeypatch):
    def mount(name, value):
        file = tmp_path / name
        file.write_text(value)
        return str(file)

    identity = dict(
        site=config.site,
        issuer=config.issuer,
        group=config.group,
        client=config.client,
        reader=config.reader,
        secret_file=mount("login", config.secret),
        read_secret_file=mount("read", config.read_secret),
        dsn_file=mount("db", config.dsn),
    )
    monkeypatch.setenv(
        "WORKBENCH_CONFIG",
        mount("config", json.dumps(dict(identity=identity, diagnostics=dict(group="check")))),
    )
    idp = IdP(config)
    with TestClient(
        create_app(transport=httpx.MockTransport(idp)), base_url=config.site, follow_redirects=False
    ) as client:
        assert client.get("/api/check").status_code == 401
        assert client.get(idp.begin(client)).status_code == 303
        assert client.get("/api/check").status_code == 403
        idp.account["groups"].append(dict(value="check"))
        rows = client.get("/api/check").json()["rows"]
        assert [r["status"] for r in rows] == ["通过", "通过", "未启用"]
        idp.account["groups"].pop()
        assert client.get("/api/check").status_code == 403
        assert client.get("/api/me").status_code == 200


def test_status_only(config, tmp_path, monkeypatch):
    idp = IdP(config)
    queries = []

    async def status(self, subject, audience, op):
        queries.append((subject, audience, op))
        return (403, {}) if audience == "non1" else (200, dict(connected=True))

    monkeypatch.setattr(DiOS, "connection", status)
    monkeypatch.setenv("WORKBENCH_CHECK_GROUP", config.group)
    with peer(tmp_path, monkeypatch) as (calls, token):
        with TestClient(
            create_app(config, httpx.MockTransport(idp)), base_url=config.site, follow_redirects=False
        ) as c:
            assert c.get(idp.begin(c)).status_code == 303
            report = c.get("/api/check")
            rows = {r["label"]: r["status"] for r in report.json()["rows"]}
            assert rows["No.N1 个人连接"] == "未授权"
            assert rows["DiOS 个人连接"] == "已连接"
            assert rows["委派工具权限"] == "无法核实"
            assert set(queries) == {("user-a", name, "status") for name in ("dios", "non1")}
            assert not calls and token not in report.text and config.secret not in report.text


def test_offline_install(tmp_path):
    root = Path(__file__).resolve().parents[1]
    bundle = tmp_path / "starter.pyz"
    target = tmp_path / "new"
    subprocess.run([sys.executable, str(root / "scripts/package.py"), str(bundle)], check=True)
    cmd = [sys.executable, str(bundle), str(target)]
    subprocess.run([sys.executable, str(bundle), "--help"], check=True, cwd=tmp_path)
    assert not (tmp_path / "--help").exists()
    subprocess.run(cmd, check=True)
    assert (target / "backend/agent_workbench/inbox.py").is_file()
    assert (target / "docs/quickstart.md").is_file()
    assert not (target / ".git").exists()
    assert not (target / "frontend/node_modules").exists()
    assert subprocess.run(cmd).returncode != 0
