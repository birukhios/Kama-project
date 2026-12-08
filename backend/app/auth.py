"""Authentication and role checks.

Two ways in:
- API keys (X-API-Key header) for service accounts and small deployments.
- OpenID Connect bearer tokens (for example from Keycloak, open source) for staff log-in.
Roles: viewer < officer < admin.
"""
from __future__ import annotations

import hmac
import logging
from dataclasses import dataclass
from functools import lru_cache

import httpx
import jwt
from fastapi import Depends, Header, HTTPException, status

from .config import get_settings

log = logging.getLogger(__name__)
RANK = {"viewer": 0, "officer": 1, "admin": 2}


@dataclass
class User:
    name: str
    role: str


def _api_keys() -> dict[str, str]:
    out = {}
    for part in filter(None, (p.strip() for p in get_settings().api_keys.split(","))):
        key, _, role = part.partition(":")
        out[key] = role if role in RANK else "viewer"
    return out


@lru_cache
def _jwks_client() -> jwt.PyJWKClient:
    issuer = get_settings().oidc_issuer.rstrip("/")
    cfg = httpx.get(f"{issuer}/.well-known/openid-configuration", timeout=10).json()
    return jwt.PyJWKClient(cfg["jwks_uri"])


def _from_jwt(token: str) -> User:
    s = get_settings()
    key = _jwks_client().get_signing_key_from_jwt(token).key
    claims = jwt.decode(token, key, algorithms=["RS256", "ES256"], audience=s.oidc_audience, issuer=s.oidc_issuer.rstrip("/"))
    roles = claims.get(s.oidc_role_claim) or claims.get("realm_access", {}).get("roles", [])
    role = max((r for r in roles if r in RANK), key=RANK.get, default="viewer")
    return User(claims.get("preferred_username") or claims.get("sub", "unknown"), role)


def current_user(x_api_key: str | None = Header(default=None), authorization: str | None = Header(default=None)) -> User:
    s = get_settings()
    keys = _api_keys()
    if x_api_key:
        for k, role in keys.items():
            if hmac.compare_digest(k, x_api_key):
                return User(f"key:{k[:4]}…", role)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid API key")
    if authorization and authorization.lower().startswith("bearer ") and s.oidc_issuer:
        try:
            return _from_jwt(authorization[7:])
        except Exception as e:  # noqa: BLE001
            log.info("JWT rejected: %s", e)
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid token") from e
    if not keys and not s.oidc_issuer:
        return User("dev", "admin")  # development mode: no auth configured
    if s.allow_anonymous_read:
        return User("anonymous", "viewer")
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in required")


def require(role: str):
    def dep(user: User = Depends(current_user)) -> User:
        if RANK[user.role] < RANK[role]:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Needs the {role} role")
        return user

    return dep
