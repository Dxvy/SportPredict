"""Tests for the guest router (routers/public.py) and its per-IP rate limit."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

import services.multisport_aggregator as aggregator
import services.odds_cache as odds_cache
from routers.public import PublicMatch, PublicMatchesResponse, PublicOdds
from services import basketball_api
from services.rate_limit import SlidingWindowLimiter, client_ip, parse_rate

# Any of these in a guest-facing field name would mean prediction data leaks.
FORBIDDEN_FRAGMENTS = ("prob", "predict", "edge", "confidence", "value_bet", "model", "form", "insight")


def _field_names(schema: dict, defs: dict) -> set[str]:
    names: set[str] = set()
    for name, prop in (schema.get("properties") or {}).items():
        names.add(name)
        for ref_holder in [prop, *(prop.get("anyOf") or []), prop.get("items") or {}]:
            ref = ref_holder.get("$ref")
            if ref:
                names |= _field_names(defs[ref.split("/")[-1]], defs)
    return names


class TestPublicSchema:
    @pytest.mark.parametrize("model", [PublicMatchesResponse, PublicMatch, PublicOdds])
    def test_no_prediction_fields(self, model):
        schema = model.model_json_schema()
        names = _field_names(schema, schema.get("$defs", {}))
        leaks = [n for n in names if any(f in n.lower() for f in FORBIDDEN_FRAGMENTS)]
        assert names and leaks == []

    def test_extra_fields_are_rejected(self):
        with pytest.raises(ValueError):
            PublicOdds(home=1.5, away=2.5, home_prob=60)  # type: ignore[call-arg]


class TestPublicEndpoint:
    @pytest.fixture
    def client(self, monkeypatch) -> TestClient:
        # Fresh caches (next refresh far in the future) so no refresh is scheduled.
        monkeypatch.setattr(aggregator, "_clock", lambda: 0.0)
        monkeypatch.setattr(odds_cache, "_clock", lambda: 0.0)
        game = basketball_api.normalize_game({
            "id": 77, "date": (datetime.now(timezone.utc) + timedelta(days=3)).isoformat(), "status": {"short": "NS", "long": "Not Started"},
            "league": {"id": 12, "name": "NBA", "season": "2026-2027"},
            "teams": {"home": {"id": 1, "name": "Boston Celtics"}, "away": {"id": 2, "name": "New York Knicks"}},
            "scores": {"home": {"total": None}, "away": {"total": None}},
        })
        for lid in aggregator.league_ids("basketball"):
            aggregator._games_cache[("basketball", lid)] = {
                "data": [game] if lid == 12 else [], "records": {}, "updated_at": "2098-12-31T00:00:00+00:00",
                "next_refresh_at": 1e12, "last_error": None,
            }
        odds_cache._cache["basketball_nba"] = {
            "data": [{"home_team": "Boston Celtics", "away_team": "New York Knicks", "bookmakers": [
                {"key": "b", "markets": [{"key": "h2h", "outcomes": [
                    {"name": "Boston Celtics", "price": 1.55}, {"name": "New York Knicks", "price": 2.5}]}]}]}],
            "updated_at": "2098-12-31T00:00:00+00:00", "next_refresh_at": 1e12, "last_error": None,
        }
        import main
        return TestClient(main.app)

    def test_matches_have_odds_and_nothing_else(self, client):
        response = client.get("/api/public/matches", params={"sport": "basketball"})
        assert response.status_code == 200
        body = response.json()
        assert body["matches"][0]["odds"] == {"home": 1.55, "draw": None, "away": 2.5}

        def keys(obj):
            if isinstance(obj, dict):
                for k, v in obj.items():
                    yield k
                    yield from keys(v)
            elif isinstance(obj, list):
                for v in obj:
                    yield from keys(v)

        assert not [k for k in keys(body) if any(f in k.lower() for f in FORBIDDEN_FRAGMENTS)]

    def test_tennis_is_not_served(self, client):
        assert client.get("/api/public/matches", params={"sport": "tennis"}).status_code == 422


class TestRateLimit:
    def test_parse_rate(self):
        assert parse_rate("30/minute") == (30, 60)
        assert parse_rate("5/seconds") == (5, 1)
        with pytest.raises(ValueError):
            parse_rate("lots")

    def test_sliding_window(self):
        limiter = SlidingWindowLimiter(2, 60)
        assert limiter.hit("ip", now=0)[0]
        assert limiter.hit("ip", now=1)[0]
        allowed, retry_after = limiter.hit("ip", now=2)
        assert not allowed and retry_after == pytest.approx(58)
        assert limiter.hit("other-ip", now=2)[0]
        assert limiter.hit("ip", now=61)[0]

    @staticmethod
    def _request(xff: str | None, peer: str = "10.0.0.1") -> Request:
        headers = [(b"x-forwarded-for", xff.encode())] if xff else []
        return Request({"type": "http", "headers": headers, "client": (peer, 1234)})

    def test_client_ip_uses_rightmost_trusted_hop(self):
        # The client can prepend anything; only the proxy-appended entry counts.
        assert client_ip(self._request("6.6.6.6, 203.0.113.9"), trusted_hops=1) == "203.0.113.9"
        assert client_ip(self._request("203.0.113.9, 10.1.1.1"), trusted_hops=2) == "203.0.113.9"

    def test_client_ip_without_proxy_header(self):
        assert client_ip(self._request(None, peer="198.51.100.4")) == "198.51.100.4"

    def test_public_router_returns_429(self, monkeypatch):
        import services.rate_limit as rate_limit
        monkeypatch.setattr(rate_limit, "_guest_limiter", SlidingWindowLimiter(2, 60))
        import main
        client = TestClient(main.app)
        headers = {"X-Forwarded-For": "203.0.113.50"}
        codes = [client.get("/api/public/leagues", headers=headers).status_code for _ in range(3)]
        assert codes == [200, 200, 429]
        # A different client is unaffected.
        assert client.get("/api/public/leagues", headers={"X-Forwarded-For": "203.0.113.51"}).status_code == 200
