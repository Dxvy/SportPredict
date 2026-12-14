"""
ESPN public scoreboard data for the US leagues (NBA, NHL, MLB, NFL).

Why ESPN
--------
api-sports' free plan refuses the current season, which kept every
non-football sport in stand-by. ESPN's public site API (no key, no account)
serves the current season, so it replaces api-sports for the leagues it
covers. It is unofficial and undocumented: everything ESPN-specific lives
in this file, and the multisport cache keeps serving the last good data if
a refresh fails.

What we fetch
-------------
- ``/scoreboard?dates=YYYYMMDD``: one day of games. ESPN rejects date ranges
  (HTTP 400), so a season is assembled day by day. A day whose games are all
  over is kept forever in ``_frozen_days``, so after the first fill a refresh
  only re-reads the last few days and the upcoming window (~20 requests).
- ``/standings`` (``apis/v2``): conference / division tables.

Output uses the internal fixture shape of multisport_common.py. League ids
stay the api-sports ones (12 = NBA, 57 = NHL, 1 = MLB / NFL), so odds keys,
predictions and the frontend don't change with the source; team and fixture
ids are ESPN's.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any

import httpx

from services.multisport_common import parse_date

logger = logging.getLogger(__name__)

_SITE_BASE = "https://site.api.espn.com/apis/site/v2/sports"
_STANDINGS_BASE = "https://site.api.espn.com/apis/v2/sports"
_TIMEOUT = httpx.Timeout(10.0, connect=5.0)
# Parallel day requests during a refresh — keeps a cold fill to a few
# seconds without hammering an unofficial endpoint.
_CONCURRENCY = 4

# How far ahead upcoming games are read (the UI shows the next 7 days).
UPCOMING_DAYS = 14
# Days before today that are always re-read: late games and stat corrections.
_RECHECK_DAYS = 2
# Upper bound on the look-back, so an off-season fill stays bounded.
_MAX_LOOKBACK_DAYS = 240

# ESPN season types: 1 preseason, 2 regular season, 3 postseason, 4 off-season.
_COUNTED_SEASON_TYPES = frozenset({2, 3})


@dataclass(frozen=True)
class EspnLeague:
    path: str          # e.g. "basketball/nba"
    name: str          # display name, same as the api-sports Competition
    season_start: tuple[int, int]  # (month, day) — first day worth reading


# (sport, api-sports league id) -> ESPN league.
LEAGUES: dict[tuple[str, int], EspnLeague] = {
    ("basketball", 12): EspnLeague("basketball/nba", "NBA", (10, 1)),
    ("hockey", 57): EspnLeague("hockey/nhl", "NHL", (10, 1)),
    ("baseball", 1): EspnLeague("baseball/mlb", "MLB", (3, 15)),
    ("american-football", 1): EspnLeague("football/nfl", "NFL", (9, 1)),
}

# (path, YYYYMMDD) -> normalized games of a day that is fully over.
_frozen_days: dict[tuple[str, str], list[dict]] = {}


class EspnError(Exception):
    """Non-2xx answer from ESPN."""

    def __init__(self, status_code: int, message: str):
        super().__init__(f"ESPN HTTP {status_code}: {message}")
        self.status_code = status_code


def covers(sport: str, league_id: int) -> bool:
    return (sport, league_id) in LEAGUES


def _make_client() -> httpx.AsyncClient:
    """Factory kept separate so tests can swap in an httpx.MockTransport."""
    return httpx.AsyncClient(timeout=_TIMEOUT)


async def _get_json(client: httpx.AsyncClient, url: str, params: dict | None = None) -> dict:
    response = await client.get(url, params=params or {})
    if response.status_code >= 400:
        raise EspnError(response.status_code, response.text[:200])
    return response.json()


# ---------------------------------------------------------------------------
# Normalizers
# ---------------------------------------------------------------------------

def _int_or_none(value: Any) -> int | None:
    if isinstance(value, dict):  # some endpoints wrap scores as {"value": ...}
        value = value.get("value")
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _status(event: dict) -> tuple[str, str]:
    """ESPN status -> (api-sports-like short code, long label)."""
    stype = (event.get("status") or {}).get("type") or {}
    name = stype.get("name") or ""
    state = stype.get("state") or ""
    label = stype.get("description") or name
    if "POSTPONED" in name:
        return "PST", label
    if "CANCELED" in name or "CANCELLED" in name:
        return "CANC", label
    if state == "pre":
        return "NS", label
    if state == "in":
        return "LIVE", label
    if state == "post" and stype.get("completed"):
        return "FT", label
    return "PST" if state == "post" else (name or "UNKNOWN"), label


def normalize_event(event: dict, sport: str, league_id: int, league_name: str) -> dict | None:
    """ESPN scoreboard event -> internal fixture shape (None if unusable)."""
    competition = (event.get("competitions") or [{}])[0]
    sides: dict[str, dict] = {}
    for comp in competition.get("competitors") or []:
        if comp.get("homeAway") in ("home", "away"):
            sides[comp["homeAway"]] = comp
    if set(sides) != {"home", "away"}:
        return None

    short, long_label = _status(event)
    finished = short == "FT"

    def team(side: str) -> dict:
        comp = sides[side]
        raw_team = comp.get("team") or {}
        return {
            "id": _int_or_none(raw_team.get("id") or comp.get("id")),
            "name": raw_team.get("displayName") or raw_team.get("name") or "",
            "winner": None,
        }

    home, away = team("home"), team("away")
    home_g = _int_or_none(sides["home"].get("score")) if short in ("FT", "LIVE") else None
    away_g = _int_or_none(sides["away"].get("score")) if short in ("FT", "LIVE") else None

    if finished and home_g is not None and away_g is not None:
        # ESPN's own winner flag covers OT / shootouts; scores are the fallback.
        if sides["home"].get("winner") is True or (sides["away"].get("winner") is not True and home_g > away_g):
            home["winner"], away["winner"] = True, False
        elif sides["away"].get("winner") is True or away_g > home_g:
            home["winner"], away["winner"] = False, True
        else:
            home["winner"], away["winner"] = False, False  # NFL tie

    return {
        "fixture": {
            "id": _int_or_none(event.get("id")),
            "date": event.get("date"),
            "status": short,
            "status_long": long_label,
        },
        "teams": {"home": home, "away": away},
        "goals": {"home": home_g, "away": away_g},
        "league": {
            "id": league_id,
            "name": league_name,
            "season": (event.get("season") or {}).get("year"),
        },
        "sport": sport,
    }


def _counted(event: dict) -> bool:
    """Regular season and playoffs only — preseason / all-star games are noise for Elo."""
    season_type = (event.get("season") or {}).get("type")
    return season_type is None or _int_or_none(season_type) in _COUNTED_SEASON_TYPES


def _day_is_over(games: list[dict], day: date, today: date) -> bool:
    """A day can be frozen once it's safely past and nothing in it can still change."""
    if day >= today - timedelta(days=_RECHECK_DAYS):
        return False
    return all(g["fixture"]["status"] in ("FT", "PST", "CANC") for g in games)


# ---------------------------------------------------------------------------
# Season window
# ---------------------------------------------------------------------------

def season_window(league: EspnLeague, today: date | None = None) -> list[date]:
    """
    Days to read: from the latest season start (bounded look-back) up to
    ``UPCOMING_DAYS`` ahead. Before a season starts, the window is just the
    upcoming days, so the first games show up as soon as they're scheduled.
    """
    today = today or datetime.now(timezone.utc).date()
    end = today + timedelta(days=UPCOMING_DAYS)
    month, day = league.season_start
    start = date(today.year, month, day)
    if start > today:
        start = date(today.year - 1, month, day)
    start = max(start, today - timedelta(days=_MAX_LOOKBACK_DAYS))
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


# ---------------------------------------------------------------------------
# Fetchers
# ---------------------------------------------------------------------------

async def _fetch_day(
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    sport: str,
    league_id: int,
    league: EspnLeague,
    day: date,
    today: date,
) -> list[dict]:
    key = (league.path, day.strftime("%Y%m%d"))
    if key in _frozen_days:
        return _frozen_days[key]
    async with sem:
        body = await _get_json(client, f"{_SITE_BASE}/{league.path}/scoreboard", {"dates": key[1], "limit": 100})
    games = [
        g for g in (
            normalize_event(ev, sport, league_id, league.name)
            for ev in body.get("events") or [] if _counted(ev)
        ) if g is not None
    ]
    if _day_is_over(games, day, today):
        _frozen_days[key] = games
    return games


async def get_season_games(sport: str, league_id: int, today: date | None = None) -> list[dict]:
    """
    Every counted game of the current season so far plus the upcoming
    window, deduplicated by event id. Raises if any day fails, so a partial
    season never replaces a complete cached one.
    """
    league = LEAGUES[(sport, league_id)]
    today = today or datetime.now(timezone.utc).date()
    sem = asyncio.Semaphore(_CONCURRENCY)
    async with _make_client() as client:
        days = await asyncio.gather(*(
            _fetch_day(client, sem, sport, league_id, league, d, today)
            for d in season_window(league, today)
        ))
    by_id: dict[int, dict] = {}
    for games in days:
        for g in games:
            if g["fixture"]["id"] is not None:
                by_id[g["fixture"]["id"]] = g
    return sorted(by_id.values(), key=lambda g: parse_date(g["fixture"]["date"]) or datetime.min.replace(tzinfo=timezone.utc))


def _stat(entry: dict, name: str) -> float | None:
    for stat in entry.get("stats") or []:
        if stat.get("name") == name and stat.get("value") is not None:
            try:
                return float(stat["value"])
            except (TypeError, ValueError):
                return None
    return None


def _standing_groups(node: dict) -> list[tuple[str | None, list[dict]]]:
    """Walk ESPN's nested children (league > conference > division) down to the tables."""
    groups: list[tuple[str | None, list[dict]]] = []
    entries = (node.get("standings") or {}).get("entries")
    if entries:
        groups.append((node.get("name"), entries))
    for child in node.get("children") or []:
        groups.extend(_standing_groups(child))
    return groups


def normalize_standings(body: dict, league_points: bool = False) -> list[dict]:
    """
    ESPN standings -> the same flat rows as multisport_common.normalize_standings.
    ``league_points``: keep the "points" stat (hockey); elsewhere it isn't a table metric.
    """
    rows: list[dict] = []
    for group, entries in _standing_groups(body):
        ordered = sorted(
            enumerate(entries),
            key=lambda pair: (_stat(pair[1], "playoffSeed") or 999, pair[0]),
        )
        for rank, (_, entry) in enumerate(ordered, start=1):
            team = entry.get("team") or {}
            played = _stat(entry, "gamesPlayed")
            if played is None:
                parts = [_stat(entry, n) for n in ("wins", "losses", "ties", "otLosses")]
                played = sum(p for p in parts if p is not None) if any(p is not None for p in parts) else None
            points = _stat(entry, "points")
            rows.append({
                "rank": rank,
                "group": group,
                "team": {"id": _int_or_none(team.get("id")), "name": team.get("displayName") or team.get("name") or ""},
                "played": int(played) if played is not None else None,
                "points": int(points) if league_points and points is not None else None,
                "form": "",
            })
    return rows


async def get_standings(sport: str, league_id: int) -> list[dict]:
    """League tables — 1 request."""
    league = LEAGUES[(sport, league_id)]
    async with _make_client() as client:
        body = await _get_json(client, f"{_STANDINGS_BASE}/{league.path}/standings")
    return normalize_standings(body, league_points=sport == "hockey")
