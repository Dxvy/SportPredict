"""
Cache layer for the api-sports sports (basketball, baseball, hockey, rugby,
american football, volleyball, handball) —
the multisport counterpart of fixtures_aggregator.py.

Differences from the football aggregator, driven by quota: api-sports' free
plan is 100 requests/day per sport, so there is no permanent polling job.
Data is refreshed on demand with stale-while-revalidate:

- Readers always get whatever is cached, immediately.
- If that entry is older than its TTL, one background refresh is scheduled
  (single-flight: concurrent readers never trigger duplicate calls).
- A failed refresh (budget reached, upstream error) keeps the stale data and
  backs off before retrying, so errors can't turn into a request storm.

One /games call per league returns the whole season (finished + upcoming),
which feeds both the fixture list and the locally computed team records /
Elo ratings — no per-team calls. Standings are a separate call per league,
fetched lazily with a longer TTL.

Data sources, per league:
- ESPN (services/espn_api.py) for NBA, NHL, MLB and NFL — free, current
  season, on by default (ESPN_ENABLED);
- api-sports for every other league, only when MULTISPORT_ENABLED is true
  (its free plan refuses the current season).
A league with neither source is simply not served.

Default TTLs (env-configurable):
  MULTISPORT_FIXTURES_TTL_SECONDS   3 h   season games (fixtures + results)
  MULTISPORT_STANDINGS_TTL_SECONDS 12 h   league tables
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from types import ModuleType
from typing import Any

from services import (
    american_football_api,
    baseball_api,
    basketball_api,
    espn_api,
    handball_api,
    hockey_api,
    rugby_api,
    volleyball_api,
)
from services.api_sports import APISportsBudgetExceeded, APISportsError
from services.multisport_common import build_team_records, is_upcoming, parse_date

logger = logging.getLogger(__name__)

SPORT_SERVICES: dict[str, ModuleType] = {
    "basketball": basketball_api,
    "baseball": baseball_api,
    "hockey": hockey_api,
    "rugby": rugby_api,
    "american-football": american_football_api,
    "volleyball": volleyball_api,
    "handball": handball_api,
}

# Sports whose market includes a draw (3-way); the others are 2-way.
DRAW_SPORTS = frozenset({"rugby", "handball"})

FIXTURES_TTL_SECONDS = int(os.getenv("MULTISPORT_FIXTURES_TTL_SECONDS", str(3 * 60 * 60)))
STANDINGS_TTL_SECONDS = int(os.getenv("MULTISPORT_STANDINGS_TTL_SECONDS", str(12 * 60 * 60)))
# Stand-by switch: api-sports' free plan doesn't serve current seasons, so the
# api-sports sports are off by default — no league is read, refreshed or
# warmed up, hence zero api-sports requests. Set to true once a plan/source
# that serves the current season is in place.
ENABLED = os.getenv("MULTISPORT_ENABLED", "false").lower() in ("1", "true", "yes")
# ESPN's public API serves the current season for free, so the leagues it
# covers are on by default, whatever MULTISPORT_ENABLED says.
ESPN_ENABLED = os.getenv("ESPN_ENABLED", "true").lower() not in ("0", "false", "no")
WARMUP_ON_STARTUP = os.getenv("MULTISPORT_WARMUP_ON_STARTUP", "true").lower() not in ("0", "false", "no")

# How long to wait before retrying after a failed refresh.
_ERROR_BACKOFF_SECONDS = 15 * 60
# A 4xx other than 429 — notably api-sports' "Free plans do not have access
# to this season" — won't resolve on its own, so retry rarely instead of
# spending a request every 15 minutes.
_CLIENT_ERROR_BACKOFF_SECONDS = 12 * 60 * 60


def _backoff_for(exc: Exception) -> float:
    if isinstance(exc, APISportsError) and 400 <= exc.status_code < 500 and exc.status_code != 429:
        return _CLIENT_ERROR_BACKOFF_SECONDS
    return _ERROR_BACKOFF_SECONDS

# Max time an authenticated request waits for a cold cache to fill.
_COLD_WAIT_SECONDS = 25.0

_games_cache: dict[tuple[str, int], dict[str, Any]] = {}
_standings_cache: dict[tuple[str, int], dict[str, Any]] = {}
_inflight: dict[tuple[str, str, int], asyncio.Task] = {}


def _clock() -> float:
    """Monotonic clock, isolated so tests can move time forward."""
    return time.monotonic()


def source(sport: str, league_id: int) -> str | None:
    """Where a league's data comes from: "espn", "api_sports", or None (not served)."""
    if ESPN_ENABLED and espn_api.covers(sport, league_id):
        return "espn"
    if ENABLED:
        return "api_sports"
    return None


def league_ids(sport: str) -> list[int]:
    """Served league IDs for a sport (placeholders with id=None and leagues without a source excluded)."""
    return [
        lid for lid, comp in SPORT_SERVICES[sport].COMPETITIONS.items()
        if comp.id is not None and source(sport, lid) is not None
    ]


def available_sports() -> dict[str, bool]:
    """Sport -> whether at least one of its leagues is served."""
    return {sport: bool(league_ids(sport)) for sport in SPORT_SERVICES}


def competitions() -> dict[str, list[dict]]:
    """Registry of the served leagues for every multisport sport — no API call."""
    return {
        sport: [{"id": c.id, "name": c.name, "country": c.country}
                for lid, c in svc.COMPETITIONS.items() if lid in league_ids(sport)]
        for sport, svc in SPORT_SERVICES.items()
    }


async def _fetch_games(sport: str, league_id: int) -> list[dict]:
    if source(sport, league_id) == "espn":
        return await espn_api.get_season_games(sport, league_id)
    return await SPORT_SERVICES[sport].get_season_games(league_id)


async def _fetch_standings(sport: str, league_id: int) -> list[dict]:
    if source(sport, league_id) == "espn":
        return await espn_api.get_standings(sport, league_id)
    return await SPORT_SERVICES[sport].get_standings(league_id)


def _empty_entry() -> dict[str, Any]:
    return {"data": [], "records": {}, "updated_at": None, "next_refresh_at": 0.0, "last_error": None}


def _is_stale(entry: dict[str, Any] | None) -> bool:
    return entry is None or _clock() >= entry["next_refresh_at"]


# ---------------------------------------------------------------------------
# Refresh (one api-sports call each)
# ---------------------------------------------------------------------------

async def refresh_league_games(sport: str, league_id: int) -> None:
    """Fetch a league's season games and rebuild its team records."""
    svc = SPORT_SERVICES[sport]
    entry = _games_cache.setdefault((sport, league_id), _empty_entry())
    try:
        games = await _fetch_games(sport, league_id)
    except APISportsBudgetExceeded as exc:
        entry["last_error"] = str(exc)
        entry["next_refresh_at"] = _clock() + _ERROR_BACKOFF_SECONDS
        return  # already logged by api_sports; keep serving stale data
    except Exception as exc:  # noqa: BLE001 — any failure keeps stale data
        logger.warning("multisport: %s league %s refresh failed (serving stale): %s", sport, league_id, exc)
        entry["last_error"] = str(exc)
        entry["next_refresh_at"] = _clock() + _backoff_for(exc)
        return

    entry["data"] = games
    entry["records"] = build_team_records(games, svc.RATING)
    entry["updated_at"] = datetime.now(timezone.utc).isoformat()
    entry["next_refresh_at"] = _clock() + FIXTURES_TTL_SECONDS
    entry["last_error"] = None
    logger.info("multisport: refreshed %s league %s — %d games", sport, league_id, len(games))


async def refresh_league_standings(sport: str, league_id: int) -> None:
    """Fetch a league table."""
    entry = _standings_cache.setdefault((sport, league_id), _empty_entry())
    try:
        rows = await _fetch_standings(sport, league_id)
    except Exception as exc:  # noqa: BLE001 — any failure keeps stale data
        if not isinstance(exc, APISportsBudgetExceeded):
            logger.warning("multisport: %s league %s standings failed (serving stale): %s", sport, league_id, exc)
        entry["last_error"] = str(exc)
        entry["next_refresh_at"] = _clock() + _backoff_for(exc)
        return

    entry["data"] = rows
    entry["updated_at"] = datetime.now(timezone.utc).isoformat()
    entry["next_refresh_at"] = _clock() + STANDINGS_TTL_SECONDS
    entry["last_error"] = None


_REFRESHERS = {"games": refresh_league_games, "standings": refresh_league_standings}


def _refresh_task(kind: str, sport: str, league_id: int) -> asyncio.Task:
    """Return the in-flight refresh for this key, starting one if needed."""
    key = (kind, sport, league_id)
    task = _inflight.get(key)
    if task is None or task.done():
        task = asyncio.create_task(_REFRESHERS[kind](sport, league_id))
        task.add_done_callback(lambda _t, k=key: _inflight.pop(k, None))
        _inflight[key] = task
    return task


def _cache_for(kind: str) -> dict[tuple[str, int], dict[str, Any]]:
    return _games_cache if kind == "games" else _standings_cache


def _read(kind: str, sport: str, league_id: int, refresh: bool) -> dict[str, Any]:
    """Non-blocking read; schedules a background refresh when stale."""
    entry = _cache_for(kind).get((sport, league_id))
    if refresh and _is_stale(entry):
        _refresh_task(kind, sport, league_id)
    return entry or _empty_entry()


async def _read_or_wait(kind: str, sport: str, league_id: int) -> dict[str, Any]:
    """Like _read, but waits (bounded) for the first fill of a cold cache."""
    entry = _cache_for(kind).get((sport, league_id))
    if entry is None or (entry["updated_at"] is None and _is_stale(entry)):
        task = _refresh_task(kind, sport, league_id)
        try:
            await asyncio.wait_for(asyncio.shield(task), timeout=_COLD_WAIT_SECONDS)
        except asyncio.TimeoutError:
            logger.info("multisport: cold %s fill for %s/%s still running", kind, sport, league_id)
    return _read(kind, sport, league_id, refresh=True)


# ---------------------------------------------------------------------------
# Readers
# ---------------------------------------------------------------------------

def _selected_leagues(sport: str, league_id: int | None) -> list[int]:
    ids = league_ids(sport)
    if league_id is None:
        return ids
    return [league_id] if league_id in ids else []


def _within(game: dict, next_days: int | None) -> bool:
    if not is_upcoming(game):
        return False
    if next_days is None:
        return True
    kickoff = parse_date(game["fixture"]["date"])
    return kickoff is not None and kickoff <= datetime.now(timezone.utc) + timedelta(days=next_days)


def upcoming_fixtures(
    sport: str,
    league_id: int | None = None,
    next_days: int | None = None,
    refresh: bool = True,
) -> dict[str, Any]:
    """
    Cached upcoming games for a sport (optionally one league), soonest first.
    Never waits on the network — safe for unauthenticated callers.
    """
    fixtures: list[dict] = []
    updated: list[str] = []
    for lid in _selected_leagues(sport, league_id):
        entry = _read("games", sport, lid, refresh)
        fixtures.extend(g for g in entry["data"] if _within(g, next_days))
        if entry["updated_at"]:
            updated.append(entry["updated_at"])
    fixtures.sort(key=lambda g: g["fixture"]["date"] or "")
    return {"fixtures": fixtures, "updated_at": min(updated) if updated else None}


async def upcoming_predictions(
    sport: str,
    league_id: int | None = None,
    next_days: int | None = 7,
) -> list[dict]:
    """
    Rule-based predictions for cached upcoming games. Waits (bounded) for a
    cold league cache — for authenticated endpoints only.
    """
    svc = SPORT_SERVICES[sport]
    results: list[dict] = []
    for lid in _selected_leagues(sport, league_id):
        entry = await _read_or_wait("games", sport, lid)
        for game in entry["data"]:
            if _within(game, next_days):
                results.append({"game": game, "prediction": svc.predict(game, entry["records"])})
    results.sort(key=lambda r: r["game"]["fixture"]["date"] or "")
    return results


async def league_standings(sport: str, league_id: int) -> dict[str, Any]:
    """Cached standings for one league (waits for a cold cache, long TTL)."""
    if league_id not in league_ids(sport):
        return {"rows": [], "updated_at": None}
    entry = await _read_or_wait("standings", sport, league_id)
    return {"rows": entry["data"], "updated_at": entry["updated_at"]}


async def warm_multisport_caches() -> None:
    """
    Fill every league's games cache once at startup, sequentially (the
    per-sport limiter in api_sports spaces calls out). Costs one request per
    configured league; skipped when MULTISPORT_WARMUP_ON_STARTUP is false.
    """
    if not WARMUP_ON_STARTUP:
        return
    for sport in SPORT_SERVICES:
        for lid in league_ids(sport):
            if _is_stale(_games_cache.get((sport, lid))):
                await _refresh_task("games", sport, lid)


def cache_status() -> dict[str, Any]:
    """Per-league freshness snapshot, for debugging."""
    return {
        f"{sport}:{lid}": {
            "games": len(entry["data"]),
            "updated_at": entry["updated_at"],
            "last_error": entry["last_error"],
            "source": source(sport, lid),
        }
        for (sport, lid), entry in _games_cache.items()
    }
