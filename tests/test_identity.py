"""Use a dedicated empty database named *_test. Each test has its own schema."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
import secrets
import time
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from workbench import users
from workbench.identity import Settings
from workbench.main import create_app


@pytest.fixture
def db():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url or not conninfo_to_dict(url)["dbname"].endswith("_test"):
        pytest.fail("TEST_DATABASE_URL must point to a dedicated *_test database")
    schema = "wb_" + secrets.token_hex(8)
    with psycopg.connect(url, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            yield make_conninfo(url, options="-c search_path=" + schema)
        finally:
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def count(db, table="app_user"):
    with psycopg.connect(db) as conn:
        return conn.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table))).fetchone()[0]


@pytest.fixture
def config(db):
    return Settings("https://app.invalid", "https://id.invalid", "app", "app-client", "reader",
                    secrets.token_urlsafe(), secrets.token_urlsafe(), db)


class IdP:
    def __init__(self, cfg):
        self.cfg = cfg
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.overrides = {}
        self.account = {"active": True, "id": "user-a", "displayName": "张三", "groups": [{"value": "app"}]}
        self.status = 200
        self.info_status = 200
        self.info_sub = None
        self.renewals = 0
        self.revokes = 0

    def __call__(self, request):
        if request.url.path == "/jwks":
            jwk = jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
            return httpx.Response(200, json={"keys": [dict(jwk, kid="k", use="sig", alg="RS256")]})
        if request.url.path == "/token":
            data = parse_qs(request.content.decode())
            if data.get("grant_type") == ["refresh_token"]:
                self.renewals += 1
                assert data["refresh_token"] == ["fresh"]
                return httpx.Response(200, json=dict(access_token="new", expires_in=300, refresh_token="fresh"))
            import base64
            verifier = data["code_verifier"][0]
            assert base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=") == self.challenge
            now = int(time.time())
            claims = dict(iss=self.cfg.issuer, sub=self.account["id"], aud=self.cfg.client,
                          iat=now, exp=now+60, nonce=self.nonce)
            claims.update(self.overrides)
            token = jwt.encode(claims, self.key, algorithm="RS256", headers={"kid": "k"})
            return httpx.Response(200, json=dict(id_token=token, access_token="initial", expires_in=300, refresh_token="fresh"))
        if request.url.path == "/userinfo":
            assert request.headers["authorization"] in ("Bearer initial", "Bearer new")
            return httpx.Response(self.info_status, json={"sub": self.info_sub or self.account["id"]})
        if request.url.path == "/revoke":
            assert parse_qs(request.content.decode())["token"] == ["fresh"]
            self.revokes += 1
            return httpx.Response(200)
        assert request.url.path == "/scim/v2/Users/" + self.account["id"]
        assert request.method == "GET"
        return httpx.Response(self.status, json=self.account)

    def begin(self, client):
        res = client.get("/auth/login")
        params = parse_qs(urlsplit(res.headers["location"]).query)
        self.nonce = params["nonce"][0]
        self.challenge = params["code_challenge"][0]
        return "/auth/callback?code=sample&state=" + params["state"][0]


@pytest.fixture
def flow(config):
    idp = IdP(config)
    with TestClient(create_app(config, httpx.MockTransport(idp)), base_url=config.site,
                    follow_redirects=False) as client:
        yield client, idp


def test_first_login_revocation_and_reentry(flow, db):
    c, idp = flow
    assert count(db) == 0
    assert c.get("/api/me").status_code == 401
    path = idp.begin(c)
    assert c.get(path).headers["location"] == "/workspace"
    assert c.get(path).status_code == 401
    user = c.get("/api/me").json()
    assert set(user) == {"id", "display_name"}
    assert c.get("/api/restricted").status_code == 403
    assert c.post("/auth/logout", headers={"Origin": "https://other.invalid"}).status_code == 403
    idp.status = 500
    assert c.get("/api/me").status_code == 503
    idp.status = 200
    assert c.get("/api/me").status_code == 200
    idp.account["groups"] = []
    assert c.get("/api/me").status_code == 403
    assert c.get("/api/me").status_code == 401
    idp.account.update(groups=[{"value":"app"}], displayName="张三（采购）")
    c.get(idp.begin(c))
    assert c.get("/api/me").json() == {"id":user["id"], "display_name":"张三（采购）"}
    assert count(db) == 1
    idp.account["active"] = False
    assert c.get("/api/me").status_code == 403
    assert count(db, "app_session") == 0


@pytest.mark.parametrize("override", [
    {"aud":"wrong"}, {"iss":"https://wrong.invalid"}, {"nonce":"bad"}, {"exp":1},
    {"azp":"other"}, {"aud":["app-client","other"]},
])
def test_invalid_token_does_not_provision(flow, db, override):
    c, idp = flow
    idp.overrides = override
    assert c.get(idp.begin(c)).headers["location"] == "/?error=401"
    assert count(db) == count(db, "app_session") == 0


@pytest.mark.parametrize("attrs,status,expected", [
    ({"groups":[]},200,403), ({"active":False},200,403), ({"groups":None},200,503),
    ({"groups":[{}]},200,503), ({},404,403), ({},500,503), ({},401,503),
])
def test_directory_rejected(flow, db, attrs, status, expected):
    c, idp = flow
    idp.account.update(attrs)
    idp.status = status
    assert c.get(idp.begin(c)).headers["location"] == "/?error=" + str(expected)
    assert count(db) == count(db, "app_session") == 0


def test_browser_binding(flow, db):
    c, idp = flow
    assert c.get("/auth/login?next=//other.invalid").status_code == 400
    path = idp.begin(c)
    assert c.get(path[:-1] + "!").status_code == 401
    c.cookies.clear()
    assert c.get(path).status_code == 401
    assert count(db) == 0


def test_account_switch_denial(flow, db):
    c, idp = flow
    c.get(idp.begin(c))
    idp.account.update(id="user-b", groups=[])
    assert c.get(idp.begin(c)).headers["location"] == "/?error=403"
    assert c.get("/api/me").status_code == 401
    assert count(db) == 1


def test_parallel_and_restart(db):
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(users.initialize, [db] * 6))
        assert count(db) == 0
        sessions = list(pool.map(lambda _: users.login(db, "issuer", "a", "张三"), range(12)))
    users.initialize(db)
    assert count(db) == 1
    assert len({users.current(db, cookie)["id"] for cookie in sessions}) == 1
    assert count(db, "app_session") == 12
    users.login(db, "issuer", "b", "张三")
    assert count(db) == 2
    users.logout(db, sessions[0])
    assert users.current(db, sessions[0]) is None
    assert users.current(db, sessions[1]) is not None


@pytest.mark.parametrize("expired", [True, False])
def test_global_logout_or_changed_subject(flow, db, expired):
    c, idp = flow
    c.get(idp.begin(c))
    idp.info_status = 503
    assert c.get("/api/me").status_code == 503
    idp.info_status = 401 if expired else 200
    idp.info_sub = "someone-else"
    assert c.get("/api/me").status_code == 401
    assert count(db, "app_session") == 0
    assert count(db) == 1


def test_refresh_and_local_sign_out(flow, db, monkeypatch):
    import time
    c, idp = flow
    c.get(idp.begin(c))
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now + 305)
    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(lambda _: c.get("/api/me"), range(4)))
    assert all(r.status_code == 200 for r in responses)
    assert idp.renewals == 1
    assert c.post("/auth/logout", headers={"Origin": "https://app.invalid"}).status_code == 200
    assert idp.revokes == 1
    assert count(db, "app_session") == 0


def test_rotated_credentials_survive_temporary_userinfo_failure(flow, monkeypatch):
    import time
    c, idp = flow
    c.get(idp.begin(c))
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now + 305)
    idp.info_status = 503
    assert c.get("/api/me").status_code == 503
    idp.info_status = 200
    assert c.get("/api/me").status_code == 200
    assert idp.renewals == 1
