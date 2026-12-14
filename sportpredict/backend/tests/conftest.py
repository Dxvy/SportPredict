"""Shared fixtures: no test may reach api-sports or The Odds API for real
(both are quota-limited), and in-process caches start empty for every test."""

from __future__ import annotations

import pytest

import services.api_sports as api_sports
import services.espn_api as espn_api
import services.multisport_aggregator as aggregator
import services.odds_cache as odds_cache


def _no_network_client():
    raise AssertionError("tests must not call api-sports — stub _make_client")


def _no_network_espn():
    raise AssertionError("tests must not call ESPN — stub espn_api._make_client")


async def _no_network_odds(*_args, **_kwargs):
    raise AssertionError("tests must not call The Odds API — stub get_odds")


async def _no_usage_sync():
    return None


@pytest.fixture(autouse=True)
def _isolate_external_apis(monkeypatch):
    monkeypatch.setattr(api_sports, "_make_client", _no_network_client)
    monkeypatch.setattr(odds_cache, "get_odds", _no_network_odds)
    monkeypatch.setattr(odds_cache, "_sync_usage", _no_usage_sync)
    # Multisport is in stand-by by default; tests exercise the enabled path.
    monkeypatch.setattr(aggregator, "ENABLED", True)
    # Existing tests exercise the api-sports path; ESPN tests turn this back on.
    monkeypatch.setattr(aggregator, "ESPN_ENABLED", False)
    monkeypatch.setattr(espn_api, "_make_client", _no_network_espn)
    espn_api._frozen_days.clear()

    api_sports._quota.clear()
    api_sports._limiters.clear()
    aggregator._games_cache.clear()
    aggregator._standings_cache.clear()
    aggregator._inflight.clear()
    odds_cache._cache.clear()
    odds_cache._inflight.clear()
    odds_cache._usage.update({"used": 0, "remaining": None, "synced_at": None, "month": None})
    yield
