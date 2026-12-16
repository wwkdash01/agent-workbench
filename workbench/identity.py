"""One trusted HQIT issuer, distinct OIDC and read-only SCIM clients."""
import base64
import hashlib
import os
import time
import re
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote_plus, urlencode, urlsplit

import httpx
import jwt
from fastapi import HTTPException

from . import users


def origin(value):
    parts = urlsplit(value)
    if not (parts.hostname and parts.scheme in {"http", "https"} and
            parts.path in {"", "/"} and not parts.username and not parts.password and
            not parts.query and not parts.fragment and "\\" not in value):
        raise ValueError("Expected a trusted site origin")
    if parts.scheme == "http" and parts.hostname not in {"localhost", "127.0.0.1"}:
        raise ValueError("HTTP is only allowed on loopback")
    return value.rstrip("/")


@dataclass(frozen=True)
class Settings:
    site: str
    issuer: str
    group: str
    client: str
    reader: str
    secret: str = field(repr=False)
    read_secret: str = field(repr=False)
    dsn: str = field(repr=False)

    def __post_init__(self):
        if origin(self.site) != self.site or origin(self.issuer) != self.issuer:
            raise ValueError("Use origins without trailing slashes")
        if not all(vars(self).values()) or self.client == self.reader or self.secret == self.read_secret:
            raise ValueError("Provide separate OIDC and read-only SCIM credentials")

    @classmethod
    def load(cls):
        def file(name):
            return Path(os.environ[name]).read_text().strip()
        return cls(origin(os.environ["APP_ORIGIN"]), origin(os.environ["HQIT_ISSUER"]),
                   os.environ["APP_GROUP_ID"], os.environ["OIDC_CLIENT_ID"], os.environ["SCIM_CLIENT_ID"],
                   file("OIDC_SECRET_FILE"), file("SCIM_SECRET_FILE"), file("DATABASE_URL_FILE"))

    @property
    def redirect(self):
        return self.site + "/auth/callback"


def begin(config, destination):
    state, cookie, nonce, verifier = [secrets.token_urlsafe(32) for _ in range(4)]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    users.remember(config.dsn, state, cookie, nonce, verifier, destination)
    query = urlencode(dict(client_id=config.client, scope="openid profile", state=state,
                           response_type="code", redirect_uri=config.redirect, nonce=nonce,
                           code_challenge=challenge, code_challenge_method="S256"))
    return config.issuer + "/authorize?" + query, state, cookie


def basic(name, secret):
    # HQIT decodes each component using unquote_plus.
    return httpx.BasicAuth(quote_plus(name), quote_plus(secret))


def exchange(client, config, code, attempt):
    try:
        res = client.post("/token", auth=basic(config.client, config.secret), data={
            "grant_type": "authorization_code", "code": code,
            "redirect_uri": config.redirect, "code_verifier": attempt["verifier"]})
        if res.status_code == 400:
            raise HTTPException(401, "登录请求无效或已使用")
        payload = res.raise_for_status().json()
        token = payload["id_token"]
        header = jwt.get_unverified_header(token)
        if header.get("alg") != "RS256" or not header.get("kid"):
            raise jwt.InvalidTokenError()
        keys = client.get("/jwks").raise_for_status().json()["keys"]
        matches = [k for k in keys if k.get("kid") == header["kid"] and k.get("kty") == "RSA"
                   and k.get("alg") == "RS256" and k.get("use") == "sig"]
        if len(matches) != 1:
            raise jwt.InvalidTokenError()
        claims = jwt.decode(token, jwt.PyJWK(matches[0]).key, algorithms=["RS256"],
                            issuer=config.issuer, audience=config.client,
                            options={"strict_aud": True,
                                     "require": ["iss", "sub", "aud", "exp", "iat", "nonce"]})
        if claims["nonce"] != attempt["nonce"] or claims.get("azp", config.client) != config.client:
            raise jwt.InvalidTokenError()
        return claims["sub"], credentials(payload)
    except jwt.PyJWTError:
        raise HTTPException(401, "身份验证未通过") from None
    except (httpx.HTTPError, KeyError, TypeError, AttributeError, ValueError):
        raise HTTPException(503, "统一登录暂不可用") from None


def eligible(client, config, sub):
    # HQIT creates UUIDs. Never interpolate untrusted path components.
    if not isinstance(sub, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,120}", sub):
        raise HTTPException(403, "统一身份标识无效")
    try:
        res = client.get("/scim/v2/Users/" + sub, auth=basic(config.reader, config.read_secret))
        if res.status_code == 404:
            raise HTTPException(403, "账号不可用")
        data = res.raise_for_status().json()
        if data["id"] != sub or type(data["active"]) is not bool or not isinstance(data["groups"], list):
            raise ValueError()
        if not data["active"] or config.group not in [g["value"] for g in data["groups"]]:
            raise HTTPException(403, "账号已停用或未获本应用访问权限")
        name = data["displayName"]
        if not isinstance(name, str) or not name.strip():
            raise ValueError()
        return name
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        raise HTTPException(503, "暂时无法核验应用资格") from None


def credentials(payload):
    access, refresh = payload.get("access_token"), payload.get("refresh_token")
    ttl = payload.get("expires_in")
    if not all(isinstance(v, str) and v and v.isascii() for v in (access, refresh)):
        raise ValueError("Missing HQIT credentials")
    if type(ttl) is not int or ttl <= 0:
        raise ValueError("Invalid HQIT lifetime")
    return {"access": access, "refresh": refresh, "expires": time.time() + ttl}


def renew(client, cfg, tokens):
    try:
        if tokens["expires"] <= time.time() + 10:
            response = client.post("/token", auth=basic(cfg.client, cfg.secret), data={
                "grant_type": "refresh_token", "refresh_token": tokens["refresh"]})
            if response.status_code == 400 and response.json().get("error") == "invalid_grant":
                raise HTTPException(401, "统一登录已失效")
            tokens = credentials(response.raise_for_status().json())
        return tokens
    except (httpx.HTTPError, KeyError, TypeError, ValueError, AttributeError):
        raise HTTPException(503, "暂时无法续期") from None


def recheck(client, subject, tokens):
    """Directory membership and the particular login session are independent."""
    try:
        response = client.get("/userinfo", headers={"Authorization": "Bearer " + tokens["access"]})
        if response.status_code == 401 or response.raise_for_status().json()["sub"] != subject:
            raise HTTPException(401, "统一登录已失效")
    except (httpx.HTTPError, KeyError, TypeError, ValueError, AttributeError):
        raise HTTPException(503, "暂时无法核验登录会话") from None


def revoke(client, cfg, tokens):
    try:
        client.post("/revoke", auth=basic(cfg.client, cfg.secret),
                    data={"token": tokens["refresh"]}, timeout=2).raise_for_status()
        return True
    except httpx.HTTPError:
        return False
