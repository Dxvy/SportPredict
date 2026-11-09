"""
Supabase JWT verification for protected endpoints.

``require_user`` is applied per router in main.py
(``dependencies=[Depends(require_user)]``), so endpoint code never changes.

Verification method is picked from the token's own ``alg`` header, so both
Supabase key setups work (and a project mid-migration accepts both):

- ``HS256`` (legacy shared secret) -> verified with SUPABASE_JWT_SECRET.
- ``RS256`` / ``ES256`` (asymmetric signing keys) -> verified against the
  project's JWKS at ``{SUPABASE_URL}/auth/v1/.well-known/jwks.json``.

Checks: signature, expiry, audience "authenticated", issuer (when
SUPABASE_URL is set), and rejects anonymous sign-ins (``is_anonymous``):
guests are meant to have no session at all, not an anonymous one.

401 = missing/invalid/expired token, 403 = valid but anonymous token.
"""

from __future__ import annotations

import logging
import os
from functools import lru_cache
from typing import Any

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

logger = logging.getLogger(__name__)

AUDIENCE = "authenticated"
_ASYMMETRIC_ALGS = frozenset({"RS256", "ES256"})
_LEEWAY_SECONDS = 10

_bearer = HTTPBearer(auto_error=False)


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status_code=401, detail=detail, headers={"WWW-Authenticate": "Bearer"})


def _supabase_url() -> str:
    return os.getenv("SUPABASE_URL", "").rstrip("/")


@lru_cache(maxsize=4)
def _jwks_client(jwks_url: str) -> jwt.PyJWKClient:
    # PyJWKClient caches fetched keys, so the JWKS endpoint is hit rarely.
    return jwt.PyJWKClient(jwks_url, cache_keys=True, lifespan=3600, timeout=5)


def verify_token(token: str) -> dict[str, Any]:
    """Validate a Supabase access token and return its claims (blocking: may fetch JWKS)."""
    try:
        alg = jwt.get_unverified_header(token).get("alg")
    except jwt.PyJWTError:
        raise _unauthorized("Malformed token") from None

    supabase_url = _supabase_url()
    if alg == "HS256":
        secret = os.getenv("SUPABASE_JWT_SECRET", "")
        if not secret:
            logger.error("auth: HS256 token received but SUPABASE_JWT_SECRET is not configured")
            raise _unauthorized("Token cannot be verified")
        key: Any = secret
    elif alg in _ASYMMETRIC_ALGS:
        if not supabase_url:
            logger.error("auth: %s token received but SUPABASE_URL is not configured", alg)
            raise _unauthorized("Token cannot be verified")
        try:
            key = _jwks_client(f"{supabase_url}/auth/v1/.well-known/jwks.json").get_signing_key_from_jwt(token).key
        except jwt.PyJWTError as exc:
            logger.warning("auth: JWKS key lookup failed: %s", exc)
            raise _unauthorized("Token cannot be verified") from None
    else:
        raise _unauthorized("Unsupported token algorithm")

    try:
        claims = jwt.decode(
            token,
            key,
            algorithms=[alg],
            audience=AUDIENCE,
            issuer=f"{supabase_url}/auth/v1" if supabase_url else None,
            leeway=_LEEWAY_SECONDS,
            options={"require": ["exp", "sub", "aud"]},
        )
    except jwt.ExpiredSignatureError:
        raise _unauthorized("Token expired") from None
    except jwt.PyJWTError:
        raise _unauthorized("Invalid token") from None

    if claims.get("is_anonymous") is True:
        raise HTTPException(status_code=403, detail="Anonymous sessions cannot use this endpoint")
    return claims


async def require_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> dict[str, Any]:
    """FastAPI dependency: 401/403 unless the request carries a valid user token."""
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise _unauthorized("Not authenticated")
    claims = await run_in_threadpool(verify_token, credentials.credentials)
    request.state.user = claims
    return claims
