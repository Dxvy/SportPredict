"""Tests for services/auth.require_user and its wiring in main.py."""

from __future__ import annotations

import time

import jwt
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from services.auth import require_user

SECRET = "test-only-secret-with-enough-length-for-hs256"


@pytest.fixture(autouse=True)
def _hs256_env(monkeypatch):
    monkeypatch.setenv("SUPABASE_JWT_SECRET", SECRET)
    monkeypatch.delenv("SUPABASE_URL", raising=False)  # no issuer check / no JWKS


def make_token(**overrides) -> str:
    claims = {"sub": "user-1", "aud": "authenticated", "exp": int(time.time()) + 300, "role": "authenticated"}
    claims.update(overrides)
    return jwt.encode(claims, SECRET, algorithm="HS256")


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()

    @app.get("/protected")
    async def protected(user: dict = Depends(require_user)):
        return {"sub": user["sub"]}

    return TestClient(app)


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_missing_token_is_401(client):
    response = client.get("/protected")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_expired_token_is_401(client):
    response = client.get("/protected", headers=bearer(make_token(exp=int(time.time()) - 3600)))
    assert response.status_code == 401
    assert response.json()["detail"] == "Token expired"


def test_anonymous_token_is_403(client):
    response = client.get("/protected", headers=bearer(make_token(is_anonymous=True)))
    assert response.status_code == 403


def test_valid_token_is_ok(client):
    response = client.get("/protected", headers=bearer(make_token(is_anonymous=False)))
    assert response.status_code == 200
    assert response.json() == {"sub": "user-1"}


def test_wrong_audience_is_401(client):
    assert client.get("/protected", headers=bearer(make_token(aud="anon"))).status_code == 401


def test_bad_signature_is_401(client):
    forged = jwt.encode({"sub": "x", "aud": "authenticated", "exp": int(time.time()) + 60},
                        "some-other-secret-with-enough-length-xx", algorithm="HS256")
    assert client.get("/protected", headers=bearer(forged)).status_code == 401


def test_garbage_token_is_401(client):
    assert client.get("/protected", headers=bearer("not-a-jwt")).status_code == 401


class TestMainWiring:
    @pytest.fixture
    def app_client(self) -> TestClient:
        import main
        return TestClient(main.app)  # no `with`: lifespan (scheduler, warm-up) doesn't run

    @pytest.mark.parametrize("path", [
        "/api/sports/leagues", "/api/combos", "/api/multisport/leagues", "/api/lottery/config/loto",
    ])
    def test_protected_routers_reject_guests(self, app_client, path):
        assert app_client.get(path).status_code == 401

    def test_insight_and_resolve_reject_guests(self, app_client):
        assert app_client.post("/api/sports/insight", json={}).status_code == 401
        assert app_client.post("/api/notifications/resolve-predictions").status_code == 401

    @pytest.mark.parametrize("path", ["/", "/health", "/api/sports/health", "/api/public/leagues"])
    def test_public_routes_stay_open(self, app_client, path):
        assert app_client.get(path).status_code == 200

    def test_protected_router_accepts_valid_token(self, app_client):
        assert app_client.get("/api/multisport/leagues", headers=bearer(make_token())).status_code == 200

    def test_cors_preflight_allows_authorization_header(self, app_client):
        response = app_client.options("/api/combos", headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        })
        assert response.status_code == 200
        assert "authorization" in response.headers["access-control-allow-headers"].lower()

    @pytest.mark.parametrize("origin", ["https://localhost", "capacitor://localhost"])
    def test_cors_allows_capacitor_webview(self, app_client, origin):
        response = app_client.options("/api/public/matches", headers={
            "Origin": origin, "Access-Control-Request-Method": "GET",
        })
        assert response.headers.get("access-control-allow-origin") == origin
