"""
Shared TTL cache in front of The Odds API, keyed by sport_key.

All odds fetching goes through services/odds_api.py's existing functions
(imported, never modified). This module only adds:

- A per-sport_key cache (ODDS_CACHE_TTL_SECONDS, default 24 h) with
  stale-while-revalidate reads, single-flight refreshes and error backoff.
- A monthly budget guard (ODDS_MONTHLY_BUDGET, default 450 of the free plan's
  500 credits). Football's existing endpoints spend from the same key, so
  usage is synced from The Odds API's ``x-requests-used`` /
  ``x-requests-remaining`` headers via the free ``/sports`` endpoint (it
  does not cost credits); between syncs, each fetch counts 1 credit locally
  (1 region x 1 market). Budget reached -> stale cache is served.
- League -> sport_key mappings that are new and local to this module:
  * multisport: NBA, Euroleague, NHL, NFL only (no volleyball or handball
    on The Odds API). Rugby union is deliberately not
    mapped — The Odds API only has Australian rugby league (NRL), which is
    a different sport, so rugby fixtures always get bookmaker_odds = None.
  * football: odds_api.LEAGUE_TO_ODDS_KEY (football-data.org codes). Every
    football odds read — guest view, combos, the /predict and /value-bets
    endpoints, the precompute job — goes through this cache, so no request
    ever triggers a live, unbudgeted Odds API call.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import datetime, timezone
from typing import Any

import httpx

from services.odds_api import (
    LEAGUE_TO_ODDS_KEY,
    OddsAPIError,
    annotate_with_value_bets,
    extract_best_odds,
    find_match_odds,
    get_odds,
)

logger = logging.getLogger(__name__)

ODDS_CACHE_TTL_SECONDS = int(os.getenv("ODDS_CACHE_TTL_SECONDS", str(24 * 60 * 60)))
ODDS_MONTHLY_BUDGET = int(os.getenv("ODDS_MONTHLY_BUDGET", "450"))

_USAGE_URL = "https://api.the-odds-api.com/v4/sports"
_USAGE_SYNC_INTERVAL_SECONDS = 30 * 60
_ERROR_BACKOFF_SECONDS = 30 * 60
# A 4xx (e.g. an out-of-season competition) won't fix itself soon: wait a full TTL.
_CLIENT_ERROR_BACKOFF_SECONDS = ODDS_CACHE_TTL_SECONDS
_COLD_WAIT_SECONDS = 15.0
_CREDITS_PER_FETCH = 1  # get_odds() defaults: regions="eu", markets="h2h"

MULTISPORT_ODDS_KEYS: dict[tuple[str, int], str] = {
    ("basketball", 12):  "basketball_nba",
    ("basketball", 120): "basketball_euroleague",
    ("hockey", 57):      "icehockey_nhl",
    ("american-football", 1): "americanfootball_nfl",
}

_cache: dict[str, dict[str, Any]] = {}
_inflight: dict[str, asyncio.Task] = {}
_usage: dict[str, Any] = {"used": 0, "remaining": None, "synced_at": None, "month": None}


def _clock() -> float:
    """Monotonic clock, isolated so tests can move time forward."""
    return time.monotonic()


def football_sport_key(competition_code: str) -> str | None:
    return LEAGUE_TO_ODDS_KEY.get(competition_code)


def multisport_sport_key(sport: str, league_id: int | None) -> str | None:
    if league_id is None:
        return None
    return MULTISPORT_ODDS_KEYS.get((sport, league_id))


# ---------------------------------------------------------------------------
# Monthly budget
# ---------------------------------------------------------------------------

def _usage_entry() -> dict[str, Any]:
    """Reset the local counter when the calendar month changes (the header sync
    corrects it if the plan's billing cycle starts on another day)."""
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    if _usage["month"] != month:
        _usage.update({"used": 0, "remaining": None, "synced_at": None, "month": month})
    return _usage


def record_usage_headers(headers: httpx.Headers | dict) -> None:
    """Adopt The Odds API's own usage counters when the headers are present."""
    entry = _usage_entry()
    used, remaining = headers.get("x-requests-used"), headers.get("x-requests-remaining")
    try:
        if used is not None:
            entry["used"] = int(float(used))
        if remaining is not None:
            entry["remaining"] = int(float(remaining))
    except ValueError:
        return
    entry["synced_at"] = _clock()


def is_budget_exhausted() -> bool:
    entry = _usage_entry()
    if entry["remaining"] is not None and entry["remaining"] <= 0:
        return True
    return entry["used"] >= ODDS_MONTHLY_BUDGET


def usage_status() -> dict[str, Any]:
    entry = _usage_entry()
    return {"used": entry["used"], "remaining_upstream": entry["remaining"], "budget": ODDS_MONTHLY_BUDGET}


async def _sync_usage() -> None:
    """Refresh usage from the free /sports endpoint, at most every 30 minutes."""
    entry = _usage_entry()
    if entry["synced_at"] is not None and _clock() - entry["synced_at"] < _USAGE_SYNC_INTERVAL_SECONDS:
        return
    api_key = os.getenv("ODDS_API_KEY", "")
    if not api_key:
        return
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=5.0)) as client:
            response = await client.get(_USAGE_URL, params={"apiKey": api_key})
        record_usage_headers(response.headers)
    except httpx.HTTPError as exc:
        logger.info("odds_cache: usage sync failed (keeping local count): %s", exc)


# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------

def _empty_entry() -> dict[str, Any]:
    return {"data": [], "updated_at": None, "next_refresh_at": 0.0, "last_error": None}


def _is_stale(entry: dict[str, Any] | None) -> bool:
    return entry is None or _clock() >= entry["next_refresh_at"]


async def refresh_odds(sport_key: str) -> None:
    """Fetch odds for one sport_key via odds_api.get_odds(), budget permitting."""
    entry = _cache.setdefault(sport_key, _empty_entry())
    await _sync_usage()
    if is_budget_exhausted():
        logger.warning("odds_cache: monthly budget reached (%s) — serving stale odds for %s",
                       usage_status(), sport_key)
        entry["last_error"] = "monthly budget reached"
        entry["next_refresh_at"] = _clock() + _ERROR_BACKOFF_SECONDS
        return

    try:
        data = await get_odds(sport_key)
    except (OddsAPIError, httpx.HTTPError) as exc:
        logger.warning("odds_cache: %s refresh failed (serving stale): %s", sport_key, exc)
        status = getattr(exc, "status_code", None)
        client_error = status is not None and 400 <= status < 500 and status != 429
        entry["last_error"] = str(exc)
        entry["next_refresh_at"] = _clock() + (_CLIENT_ERROR_BACKOFF_SECONDS if client_error else _ERROR_BACKOFF_SECONDS)
        return

    _usage_entry()["used"] += _CREDITS_PER_FETCH
    entry["data"] = data if isinstance(data, list) else []
    entry["updated_at"] = datetime.now(timezone.utc).isoformat()
    entry["next_refresh_at"] = _clock() + ODDS_CACHE_TTL_SECONDS
    entry["last_error"] = None


def _refresh_task(sport_key: str) -> asyncio.Task:
    task = _inflight.get(sport_key)
    if task is None or task.done():
        task = asyncio.create_task(refresh_odds(sport_key))
        task.add_done_callback(lambda _t, k=sport_key: _inflight.pop(k, None))
        _inflight[sport_key] = task
    return task


def read_odds(sport_key: str, refresh: bool = True) -> dict[str, Any]:
    """
    Non-blocking read. Schedules one background refresh when the entry is
    stale and ``refresh`` is True; ``refresh=False`` is a pure cache peek.
    """
    entry = _cache.get(sport_key)
    if refresh and _is_stale(entry):
        _refresh_task(sport_key)
    return entry or _empty_entry()


async def read_odds_or_wait(sport_key: str) -> dict[str, Any]:
    """Like read_odds, but waits (bounded) for the first fill of a cold key."""
    entry = _cache.get(sport_key)
    if entry is None or (entry["updated_at"] is None and _is_stale(entry)):
        try:
            await asyncio.wait_for(asyncio.shield(_refresh_task(sport_key)), timeout=_COLD_WAIT_SECONDS)
        except asyncio.TimeoutError:
            pass
    return read_odds(sport_key)


# ---------------------------------------------------------------------------
# Matching helpers
# ---------------------------------------------------------------------------

async def football_league_odds(competition_code: str) -> list[dict]:
    """Cached odds events for a football competition ([] if unmapped or unavailable)."""
    sport_key = football_sport_key(competition_code)
    if sport_key is None:
        return []
    return (await read_odds_or_wait(sport_key))["data"]


def best_prices(
    odds_list: list[dict], home_team: str, away_team: str, allow_draw: bool, kickoff: str | None = None,
) -> dict | None:
    """Best decimal price per outcome for one match, or None if not listed."""
    match = find_match_odds(odds_list, home_team, away_team, kickoff)
    if match is None:
        return None
    prices = {
        "home": extract_best_odds(match, "home"),
        "draw": extract_best_odds(match, "draw") if allow_draw else None,
        "away": extract_best_odds(match, "away"),
    }
    if prices["home"] is None and prices["away"] is None:
        return None
    return prices


async def annotate_multisport_prediction(sport: str, game: dict, prediction: dict) -> dict:
    """
    Add bookmaker_odds / edge / is_value_bet to a multisport prediction using
    cached odds. Unmapped leagues (all rugby, baseball, LNB) get no odds.
    """
    sport_key = multisport_sport_key(sport, game["league"]["id"])
    if sport_key is None:
        return {**prediction, "is_value_bet": False, "bookmaker_odds": None, "edge": None}
    entry = await read_odds_or_wait(sport_key)
    match = find_match_odds(
        entry["data"], game["teams"]["home"]["name"], game["teams"]["away"]["name"], game["fixture"]["date"],
    )
    return annotate_with_value_bets(prediction, match)


def cache_status() -> dict[str, Any]:
    return {
        "usage": usage_status(),
        "keys": {
            key: {"matches": len(e["data"]), "updated_at": e["updated_at"], "last_error": e["last_error"]}
            for key, e in _cache.items()
        },
    }
