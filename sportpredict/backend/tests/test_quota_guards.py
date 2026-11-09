"""Tests for the two upstream quota guards: api-sports' per-sport daily
budget (services/api_sports.py) and The Odds API's monthly budget + TTL
cache (services/odds_cache.py)."""

from __future__ import annotations

import asyncio
from datetime import date

import httpx
import pytest

import services.api_sports as api_sports
import services.odds_cache as odds_cache
from services.api_sports import APISportsBudgetExceeded, APISportsError, api_sports_get


# ---------------------------------------------------------------------------
# api-sports
# ---------------------------------------------------------------------------

class _CallLog(list):
    """Paths requested so far, plus a queue of scripted responses."""

    def __init__(self) -> None:
        super().__init__()
        self.responses: list[httpx.Response] = []


@pytest.fixture
def api_sports_calls(monkeypatch):
    """Route api-sports traffic to a scripted handler; returns the call log."""
    calls = _CallLog()
    responses = calls.responses

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if responses:
            return responses.pop(0)
        return httpx.Response(200, json={"errors": [], "response": []})

    monkeypatch.setattr(api_sports, "_make_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    monkeypatch.setattr(api_sports, "_DEFAULT_RETRY_AFTER_SECONDS", 0.0)  # no real waits on 429
    return calls


async def test_budget_guard_blocks_calls_once_spent(api_sports_calls, monkeypatch):
    monkeypatch.setattr(api_sports, "DAILY_BUDGET", 2)
    await api_sports_get("basketball", "/games")
    await api_sports_get("basketball", "/games")
    with pytest.raises(APISportsBudgetExceeded):
        await api_sports_get("basketball", "/games")
    assert len(api_sports_calls) == 2  # the third call never left the process


async def test_budget_is_per_sport(api_sports_calls, monkeypatch):
    monkeypatch.setattr(api_sports, "DAILY_BUDGET", 1)
    await api_sports_get("basketball", "/games")
    await api_sports_get("hockey", "/games")  # separate quota
    assert len(api_sports_calls) == 2


async def test_counter_syncs_from_response_headers(api_sports_calls):
    api_sports_calls.responses.append(httpx.Response(
        200, json={"errors": [], "response": []},
        headers={"x-ratelimit-requests-limit": "100", "x-ratelimit-requests-remaining": "5"},
    ))
    await api_sports_get("rugby", "/games")
    assert api_sports._quota_entry("rugby")["used"] == 95
    assert api_sports.is_budget_exhausted("rugby")  # 95 >= default budget of 90


async def test_counter_resets_at_utc_midnight(api_sports_calls, monkeypatch):
    monkeypatch.setattr(api_sports, "DAILY_BUDGET", 1)
    monkeypatch.setattr(api_sports, "_today_utc", lambda: date(2026, 11, 9))
    await api_sports_get("hockey", "/games")
    assert api_sports.is_budget_exhausted("hockey")

    monkeypatch.setattr(api_sports, "_today_utc", lambda: date(2026, 11, 10))
    assert not api_sports.is_budget_exhausted("hockey")


async def test_status_is_free_and_never_blocked(api_sports_calls, monkeypatch):
    monkeypatch.setattr(api_sports, "DAILY_BUDGET", 0)
    await api_sports_get("baseball", "/status")
    assert api_sports_calls == ["/status"]
    assert api_sports._quota_entry("baseball")["used"] == 0


async def test_429_is_retried(api_sports_calls):
    api_sports_calls.responses.extend([
        httpx.Response(429, headers={"Retry-After": "0"}),
        httpx.Response(200, json={"errors": [], "response": [{"id": 1}]}),
    ])
    body = await api_sports_get("basketball", "/games")
    assert body["response"] == [{"id": 1}]
    assert len(api_sports_calls) == 2


async def test_429_retries_exhausted(api_sports_calls):
    api_sports_calls.responses.extend([httpx.Response(429)] * 5)
    with pytest.raises(APISportsError) as exc:
        await api_sports_get("basketball", "/games")
    assert exc.value.status_code == 429


async def test_upstream_daily_limit_error_trips_the_guard(api_sports_calls):
    api_sports_calls.responses.append(httpx.Response(
        200, json={"errors": {"requests": "You have reached the request limit for the day"}, "response": []},
    ))
    with pytest.raises(APISportsError):
        await api_sports_get("rugby", "/games")
    assert api_sports.is_budget_exhausted("rugby")


async def test_inactive_sport_is_rejected_before_any_call(api_sports_calls):
    with pytest.raises(ValueError):
        await api_sports_get("mma", "/games")
    assert api_sports_calls == []


# ---------------------------------------------------------------------------
# The Odds API cache
# ---------------------------------------------------------------------------

@pytest.fixture
def odds_calls(monkeypatch):
    calls: list[str] = []

    async def fake_get_odds(sport_key, regions="eu", markets="h2h"):
        calls.append(sport_key)
        return [{"home_team": "Boston Celtics", "away_team": "New York Knicks", "bookmakers": [
            {"key": "b1", "markets": [{"key": "h2h", "outcomes": [
                {"name": "Boston Celtics", "price": 1.6}, {"name": "New York Knicks", "price": 2.4},
            ]}]},
        ]}]

    monkeypatch.setattr(odds_cache, "get_odds", fake_get_odds)
    return calls


async def test_odds_ttl(odds_calls, monkeypatch):
    now = [5000.0]
    monkeypatch.setattr(odds_cache, "_clock", lambda: now[0])

    await odds_cache.read_odds_or_wait("basketball_nba")
    odds_cache.read_odds("basketball_nba")
    await asyncio.sleep(0)
    assert odds_calls == ["basketball_nba"]  # still fresh: served from cache

    now[0] += odds_cache.ODDS_CACHE_TTL_SECONDS + 1
    entry = odds_cache.read_odds("basketball_nba")  # stale: served now, refreshed in background
    assert entry["data"]
    await asyncio.gather(*odds_cache._inflight.values())
    assert odds_calls == ["basketball_nba", "basketball_nba"]


async def test_odds_budget_reached_serves_stale(odds_calls, monkeypatch):
    now = [5000.0]
    monkeypatch.setattr(odds_cache, "_clock", lambda: now[0])
    await odds_cache.refresh_odds("icehockey_nhl")

    odds_cache.record_usage_headers({"x-requests-used": "450", "x-requests-remaining": "50"})
    assert odds_cache.is_budget_exhausted()

    now[0] += odds_cache.ODDS_CACHE_TTL_SECONDS + 1
    await odds_cache.refresh_odds("icehockey_nhl")
    assert odds_calls == ["icehockey_nhl"]  # no second fetch
    assert odds_cache.read_odds("icehockey_nhl", refresh=False)["data"]  # stale data kept


async def test_odds_upstream_zero_remaining_exhausts(monkeypatch):
    odds_cache.record_usage_headers({"x-requests-used": "10", "x-requests-remaining": "0"})
    assert odds_cache.is_budget_exhausted()


async def test_rugby_never_gets_odds(odds_calls):
    game = {"league": {"id": 16}, "fixture": {"date": None},
            "teams": {"home": {"name": "Toulouse"}, "away": {"name": "Toulon"}}}
    pred = {"prediction": "HOME", "home_prob": 60.0, "draw_prob": 4.0, "away_prob": 36.0}
    out = await odds_cache.annotate_multisport_prediction("rugby", game, pred)
    assert out["bookmaker_odds"] is None and out["is_value_bet"] is False
    assert odds_calls == []


async def test_nba_prediction_is_annotated_from_cache(odds_calls):
    game = {"league": {"id": 12}, "fixture": {"date": None},
            "teams": {"home": {"name": "Boston Celtics"}, "away": {"name": "New York Knicks"}}}
    pred = {"prediction": "HOME", "home_prob": 70.0, "draw_prob": 0.0, "away_prob": 30.0}
    out = await odds_cache.annotate_multisport_prediction("basketball", game, pred)
    assert out["bookmaker_odds"] == 1.6
    assert out["is_value_bet"] is True  # 70% vs 62.5% implied
