"""Tests for the admin panel API (routers/admin.py, services/admin_auth.py, services/admin_stats.py)."""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import jwt
import pytest
from fastapi.testclient import TestClient

import routers.admin as admin_router
from services.admin_auth import is_admin
from services.admin_stats import collect_stats, prediction_summary

SECRET = "test-only-secret-with-enough-length-for-hs256"
ADMIN_EMAIL = "boss@example.com"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("SUPABASE_JWT_SECRET", SECRET)
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.setenv("ADMIN_EMAILS", f" Other@example.com , {ADMIN_EMAIL.upper()} ")
    monkeypatch.setenv("ADMIN_USER_IDS", "admin-by-id")
    admin_router._manual_runs.clear()


def bearer(sub: str = "user-1", email: str | None = "someone@example.com", **extra) -> dict:
    claims = {"sub": sub, "aud": "authenticated", "exp": int(time.time()) + 300, "email": email, **extra}
    return {"Authorization": f"Bearer {jwt.encode(claims, SECRET, algorithm='HS256')}"}


@pytest.fixture
def client() -> TestClient:
    import main
    return TestClient(main.app)


class TestIsAdmin:
    def test_email_match_is_case_insensitive(self):
        assert is_admin({"sub": "x", "email": "boss@EXAMPLE.com"})

    def test_user_id_match(self):
        assert is_admin({"sub": "admin-by-id", "email": None})

    def test_other_user_is_not_admin(self):
        assert not is_admin({"sub": "x", "email": "someone@example.com"})

    def test_closed_when_unconfigured(self, monkeypatch):
        monkeypatch.delenv("ADMIN_EMAILS")
        monkeypatch.delenv("ADMIN_USER_IDS")
        assert not is_admin({"sub": "", "email": ""})
        assert not is_admin({"sub": "admin-by-id", "email": ADMIN_EMAIL})


class TestAccess:
    def test_me_requires_session(self, client):
        assert client.get("/api/admin/me").status_code == 401

    def test_me_reports_flag(self, client):
        assert client.get("/api/admin/me", headers=bearer()).json()["is_admin"] is False
        assert client.get("/api/admin/me", headers=bearer(email=ADMIN_EMAIL)).json()["is_admin"] is True

    @pytest.mark.parametrize("method,path", [
        ("get", "/api/admin/overview"),
        ("get", "/api/admin/stats"),
        ("post", "/api/admin/jobs/reload_model"),
        ("post", "/api/notifications/resolve-predictions"),
    ])
    def test_admin_routes_reject_regular_users(self, client, method, path):
        assert getattr(client, method)(path).status_code == 401
        assert getattr(client, method)(path, headers=bearer()).status_code == 403

    def test_anonymous_session_is_rejected_even_with_admin_email(self, client):
        response = client.get("/api/admin/overview", headers=bearer(email=ADMIN_EMAIL, is_anonymous=True))
        assert response.status_code == 403


class TestOverview:
    def test_overview_shape_and_no_secret_values(self, client, monkeypatch):
        monkeypatch.setenv("ODDS_API_KEY", "super-secret-value")
        response = client.get("/api/admin/overview", headers=bearer(email=ADMIN_EMAIL))
        assert response.status_code == 200
        body = response.json()
        assert {"model", "jobs", "quotas", "manual_jobs", "config", "fixtures_cache"} <= body.keys()
        assert body["config"]["ODDS_API_KEY"] is True
        assert "super-secret-value" not in response.text


class TestJobs:
    def test_unknown_job_is_404(self, client):
        assert client.post("/api/admin/jobs/nope", headers=bearer(email=ADMIN_EMAIL)).status_code == 404

    def test_run_job_records_result(self):
        async def fake_job():
            return 7

        admin_router._manual_runs["x"] = {"running": True}
        asyncio.run(admin_router._run_job("x", fake_job))
        assert admin_router._manual_runs["x"]["running"] is False
        assert admin_router._manual_runs["x"]["result"] == 7

    def test_run_job_records_error(self):
        async def failing_job():
            raise RuntimeError("boom")

        admin_router._manual_runs["x"] = {"running": True}
        asyncio.run(admin_router._run_job("x", failing_job))
        assert admin_router._manual_runs["x"]["error"] == "boom"

    def test_running_job_is_409(self, client):
        admin_router._manual_runs["reload_model"] = {"running": True}
        response = client.post("/api/admin/jobs/reload_model", headers=bearer(email=ADMIN_EMAIL))
        assert response.status_code == 409


# ── Stats ────────────────────────────────────────────────────────────────────

NOW = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)
RECENT = (NOW - timedelta(days=1)).isoformat()
OLD = (NOW - timedelta(days=30)).isoformat()


class _Query:
    def __init__(self, rows):
        self._rows = rows
        self._range = (0, len(rows))

    def select(self, _cols):
        return self

    def range(self, start, end):
        self._range = (start, end + 1)
        return self

    def execute(self):
        return SimpleNamespace(data=self._rows[self._range[0]:self._range[1]])


class _FakeClient:
    def __init__(self, tables, users):
        self._tables = tables
        self.auth = SimpleNamespace(admin=SimpleNamespace(
            list_users=lambda page, per_page: users[(page - 1) * per_page: page * per_page]))

    def table(self, name):
        return _Query(self._tables.get(name, []))


def _user(uid, email, created, provider="google", anonymous=False):
    return SimpleNamespace(id=uid, email=email, app_metadata={"provider": provider},
                           created_at=created, last_sign_in_at=created, is_anonymous=anonymous)


def test_prediction_summary_accuracy_and_buckets():
    rows = [
        {"result": "HOME", "correct": True, "confidence": 72, "created_at": RECENT},
        {"result": "AWAY", "correct": False, "confidence": 55, "created_at": OLD},
        {"result": "HOME", "correct": True, "confidence": 58, "created_at": OLD},
        {"result": None, "correct": None, "confidence": 40, "created_at": RECENT},
    ]
    summary = prediction_summary(rows, now=NOW)
    assert summary["total"] == 4 and summary["pending"] == 1 and summary["resolved"] == 3
    assert summary["accuracy"] == pytest.approx(66.7)
    assert summary["last_7d"] == 2
    buckets = {b["label"]: b for b in summary["by_confidence"]}
    assert buckets["50-60%"]["resolved"] == 2 and buckets["50-60%"]["accuracy"] == 50.0
    assert buckets["70%+"]["accuracy"] == 100.0
    assert buckets["0-50%"]["accuracy"] is None


def test_collect_stats_paginates_and_joins_users():
    predictions = [{"user_id": "u1", "result": "HOME", "correct": True, "confidence": 60, "created_at": OLD}] * 2500
    client = _FakeClient(
        tables={
            "prediction_history": predictions,
            "lottery_grids": [{"user_id": "u2"}],
            "push_subscriptions": [{"user_id": "u1"}, {"user_id": "u1"}],
        },
        users=[_user("u1", "a@x.com", OLD), _user("u2", "b@x.com", RECENT, provider="email"),
               _user("anon", None, RECENT, anonymous=True)],
    )
    stats = collect_stats(client)
    assert stats["predictions"]["total"] == 2500  # more than one 1000-row page
    assert stats["users"]["total"] == 2
    assert stats["users"]["by_provider"] == {"email": 1, "google": 1}
    assert stats["push_subscriptions"] == {"total": 2, "users": 1}
    by_email = {u["email"]: u for u in stats["user_list"]}
    assert by_email["a@x.com"]["predictions"] == 2500 and by_email["a@x.com"]["accuracy"] == 100.0
    assert by_email["b@x.com"]["grids"] == 1
    assert [u["email"] for u in stats["user_list"]] == ["b@x.com", "a@x.com"]  # newest first
