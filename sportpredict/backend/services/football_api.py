"""
Async wrapper around the API-Football v3 REST API.

Docs: https://www.football-data.org/documentation/quickstart
All endpoints require the RapidAPI key in the request headers.
"""

import asyncio
import os
import logging
import time
from typing import Any, Literal

import httpx
from dotenv import load_dotenv

from datetime import datetime, timezone

load_dotenv()

logger = logging.getLogger(__name__)

BASE_URL = "https://api.football-data.org/v4"
_TIMEOUT = httpx.Timeout(10.0, connect=5.0)

_API_KEY = os.getenv("FOOTBALL_DATA_KEY", "")
_HEADERS = {
    "X-Auth-Token": _API_KEY,
}


# ---------------------------------------------------------------------------
# Global rate limiter — every football-data.org call funnels through _get(),
# so a single sliding-window limiter here bounds ALL call sites at once
# (predict/batch's concurrent asyncio.gather calls included). Capped below
# the free-tier's 10 req/min to leave margin for clock skew between requests.
# ---------------------------------------------------------------------------
_MAX_REQUESTS_PER_MINUTE = 9
_MAX_RETRIES = 3


class _RateLimiter:
    """Async sliding-window limiter shared by every caller of _get()."""

    def __init__(self, max_per_minute: int) -> None:
        self._max = max_per_minute
        self._lock = asyncio.Lock()
        self._timestamps: list[float] = []

    async def acquire(self) -> None:
        async with self._lock:
            while True:
                now = time.monotonic()
                self._timestamps = [t for t in self._timestamps if now - t < 60]
                if len(self._timestamps) < self._max:
                    self._timestamps.append(now)
                    return
                wait = 60 - (now - self._timestamps[0])
                logger.info("Rate limiter: at %d req/min cap, waiting %.1fs", self._max, wait)
                await asyncio.sleep(max(wait, 0.1))


_rate_limiter = _RateLimiter(_MAX_REQUESTS_PER_MINUTE)


# ---------------------------------------------------------------------------
# Simple in-memory TTL cache — team stats and H2H are shared by many fixtures
# (a team appears in several upcoming matches), so caching them avoids
# redundant football-data.org calls within the same freshness window.
# ---------------------------------------------------------------------------
_CACHE_TTL_SECONDS = 6 * 60 * 60  # several hours

_team_stats_cache: dict[tuple, tuple[float, dict]] = {}
_h2h_cache: dict[tuple, tuple[float, list]] = {}


def _cache_get(cache: dict, key: tuple) -> Any | None:
    entry = cache.get(key)
    if entry is None:
        return None
    cached_at, value = entry
    if time.monotonic() - cached_at > _CACHE_TTL_SECONDS:
        del cache[key]
        return None
    return value


def _cache_set(cache: dict, key: tuple, value: Any) -> None:
    cache[key] = (time.monotonic(), value)

# ---------------------------------------------------------------------------
# Season auto-resolution
# ---------------------------------------------------------------------------
# Domestic leagues run on a single-year "season" label that starts mid-year
# (e.g. season=2024 covers Aug 2024 -> May 2025), so the correct value is
# simply "current year, or last year if we're before the new season kicks
# off in July". International tournaments (World Cup, Euro) are different:
# they're one-off summer events, only happen on fixed multi-year cycles, and
# football-data.org expects the *year the tournament is played in*, not a
# season span. Hardcoding the next known edition per competition avoids
# silently querying the wrong year (or a year with no data at all) for cups
# that aren't running every season like the domestic leagues are.

# Competition codes that follow the "one tournament every few years" pattern,
# mapped to the year of their next/current edition. Update these once each
# cycle is announced — there's no reliable way to compute them from a formula.
_FIXED_EDITION_YEARS: dict[str, int] = {
    "WC": 2026,  # FIFA World Cup — next edition: USA/Canada/Mexico 2026
    "EC": 2024,  # UEFA European Championship — most recent edition: Germany 2024
}

# Month (1-12) after which a domestic league's new season is considered to
# have started. Before July, "this season" still refers to last year's label.
_DOMESTIC_SEASON_ROLLOVER_MONTH = 7


def resolve_season(competition_code: str, today: datetime | None = None) -> int:
    """
    Return the football-data.org ``season`` value to use for a competition,
    without the caller needing to know whether it's a domestic league or an
    international tournament.

    - Fixed-edition competitions (World Cup, Euro) always return their known
      edition year from ``_FIXED_EDITION_YEARS``, regardless of today's date.
    - Domestic leagues return the current year, or the previous year if
      today's date falls before the new season's rollover month (since the
      league season spans two calendar years).
    """
    if competition_code in _FIXED_EDITION_YEARS:
        return _FIXED_EDITION_YEARS[competition_code]

    now = today or datetime.now(timezone.utc)
    if now.month < _DOMESTIC_SEASON_ROLLOVER_MONTH:
        return now.year - 1
    return now.year

class APIFootballError(Exception):
    """Raised when the API returns an unexpected status or an error payload."""

    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        super().__init__(f"football-data.org error {status_code}: {detail}")


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

async def _get(path: str, params: dict[str, Any] = None) -> Any:
    """
    Make a single GET request and return the full parsed JSON body.

    Every call passes through the shared rate limiter first, then retries on
    429 honoring the server's ``Retry-After`` header (falling back to a fixed
    backoff if the header is absent) before giving up.

    Unlike the previous wrapper we return the full body (not just body["response"])
    because football-data.org structures vary per endpoint — each normalizer
    below handles its own key extraction.
    """
    url = f"{BASE_URL}{path}"

    for attempt in range(_MAX_RETRIES + 1):
        await _rate_limiter.acquire()

        async with httpx.AsyncClient(headers=_HEADERS, timeout=_TIMEOUT) as client:
            response = await client.get(url, params=params or {})

        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After")
            wait = float(retry_after) if retry_after and retry_after.isdigit() else 15.0
            if attempt >= _MAX_RETRIES:
                raise APIFootballError(429, "Rate limit reached — retries exhausted")
            logger.warning(
                "429 from football-data.org (attempt %d/%d) — retrying in %.0fs",
                attempt + 1, _MAX_RETRIES, wait,
            )
            await asyncio.sleep(wait)
            continue

        if response.status_code not in (200, 201):
            raise APIFootballError(response.status_code, response.text[:200])

        return response.json()

    raise APIFootballError(429, "Rate limit reached — retries exhausted")


# ---------------------------------------------------------------------------
# Normalizers — convert football-data.org shapes into the API-Football shapes
# that features.py already expects. Isolating them here means only this file
# ever needs to change if the upstream API evolves.
# ---------------------------------------------------------------------------

def _normalize_match(match: dict, competition_name: str = "", competition_code: str = "") -> dict:
    """
    Convert a football-data.org match object into the API-Football fixture shape.

    API-Football shape (what features.py expects):
    {
      "fixture": { "id": int, "date": str },
      "teams": {
        "home": { "id": int, "name": str, "winner": bool | None },
        "away": { "id": int, "name": str, "winner": bool | None }
      },
      "goals": { "home": int | None, "away": int | None },
      "league": { "name": str, "id": str }
    }

    ``league.id`` holds the football-data.org competition *code* (e.g. "PL"),
    not football-data.org's internal numeric id — the rest of this app
    (fixtures/predict/value-bets routes) identifies competitions by code.
    """
    score    = match.get("score", {})
    full     = score.get("fullTime", {})
    home_g   = full.get("home")
    away_g   = full.get("away")

    # Determine winner flags (None = not played yet)
    winner_code = score.get("winner")          # "HOME_TEAM" | "AWAY_TEAM" | "DRAW" | None
    home_winner = True  if winner_code == "HOME_TEAM" else (False if winner_code in ("AWAY_TEAM", "DRAW") else None)
    away_winner = True  if winner_code == "AWAY_TEAM" else (False if winner_code in ("HOME_TEAM", "DRAW") else None)

    return {
        "fixture": {
            "id":   match.get("id"),
            "date": match.get("utcDate"),
        },
        "teams": {
            "home": {
                "id":     match.get("homeTeam", {}).get("id"),
                "name":   match.get("homeTeam", {}).get("name", ""),
                "winner": home_winner,
            },
            "away": {
                "id":     match.get("awayTeam", {}).get("id"),
                "name":   match.get("awayTeam", {}).get("name", ""),
                "winner": away_winner,
            },
        },
        "goals": { "home": home_g, "away": away_g },
        "league": {
            "name": competition_name or match.get("competition", {}).get("name", ""),
            "id":   competition_code or match.get("competition", {}).get("code", ""),
        },
    }


def _compute_team_stats(team_id: int, matches: list[dict], league_name: str) -> dict:
    """
    Build a synthetic team-stats object from a list of finished matches.

    Mirrors the shape returned by API-Football /teams/statistics so that
    features.py can access: stats["form"], stats["goals"]["for"]["average"]["home"],
    stats["team"]["id"], etc.
    """
    form_chars = []
    home_goals_for:   list[int] = []
    away_goals_for:   list[int] = []
    home_goals_against: list[int] = []
    away_goals_against: list[int] = []
    # Wins/draws/losses are tracked separately per venue — previously these were
    # combined home+away totals assigned to BOTH the "home" and "away" keys,
    # which inflated extract_win_rates() (total wins / home-only games played).
    wins_home = draws_home = losses_home = 0
    wins_away = draws_away = losses_away = 0

    for m in matches:
        score   = m.get("score", {})
        full    = score.get("fullTime", {})
        home_g  = full.get("home") or 0
        away_g  = full.get("away") or 0
        winner  = score.get("winner")       # "HOME_TEAM" | "AWAY_TEAM" | "DRAW"

        is_home = m.get("homeTeam", {}).get("id") == team_id

        if is_home:
            home_goals_for.append(home_g)
            home_goals_against.append(away_g)
            if winner == "HOME_TEAM":
                form_chars.append("W"); wins_home += 1
            elif winner == "AWAY_TEAM":
                form_chars.append("L"); losses_home += 1
            else:
                form_chars.append("D"); draws_home += 1
        else:
            away_goals_for.append(away_g)
            away_goals_against.append(home_g)
            if winner == "AWAY_TEAM":
                form_chars.append("W"); wins_away += 1
            elif winner == "HOME_TEAM":
                form_chars.append("L"); losses_away += 1
            else:
                form_chars.append("D"); draws_away += 1

    def avg(lst: list) -> str:
        return f"{sum(lst)/len(lst):.2f}" if lst else "0.00"

    played_home = wins_home + draws_home + losses_home
    played_away = wins_away + draws_away + losses_away

    return {
        "team": { "id": team_id },
        "league": { "name": league_name },
        # Form string — last 5 results, most-recent last (same convention as API-Football)
        "form": "".join(form_chars[-5:]),
        "fixtures": {
            "played": { "home": played_home, "away": played_away, "total": played_home + played_away },
            "wins":   { "home": wins_home,   "away": wins_away,   "total": wins_home + wins_away   },
            "draws":  { "home": draws_home,  "away": draws_away,  "total": draws_home + draws_away  },
            "loses":  { "home": losses_home, "away": losses_away, "total": losses_home + losses_away },
        },
        "goals": {
            "for": {
                "average": {
                    "home":  avg(home_goals_for),
                    "away":  avg(away_goals_for),
                    "total": avg(home_goals_for + away_goals_for),
                }
            },
            "against": {
                "average": {
                    "home":  avg(home_goals_against),
                    "away":  avg(away_goals_against),
                    "total": avg(home_goals_against + away_goals_against),
                }
            },
        },
    }


# ---------------------------------------------------------------------------
# Public API — identical signatures to the previous API-Football wrapper
# (except league_id is now str, e.g. "PL" instead of 39)
# ---------------------------------------------------------------------------

async def get_fixtures(league_id: str, season: int | None = None, next_n: int = 10) -> list[dict]:
    """
    Return the next ``next_n`` upcoming fixtures for a given competition.

    league_id must be a football-data.org competition code, e.g.:
      "PL"  = Premier League       "FL1" = Ligue 1
      "PD"  = La Liga              "BL1" = Bundesliga
      "SA"  = Serie A              "CL"  = Champions League
      "WC"  = FIFA World Cup       "EC"  = European Championship

    If ``season`` is not provided, it's resolved automatically based on the
    competition: domestic leagues use the current season year, while
    tournaments like the World Cup or Euro use their known edition year
    (see ``resolve_season``). Pass it explicitly to override this — e.g. to
    pull historical seasons for analysis.

    Output shape is identical to the old API-Football wrapper so the router
    and any consumers never need to change.
    """
    resolved_season = season if season is not None else resolve_season(league_id)
    logger.info("Fetching fixtures — competition=%s season=%d", league_id, resolved_season)
    body = await _get(
        f"/competitions/{league_id}/matches",
        # "TIMED" = kick-off time confirmed (most upcoming matches during live tournaments)
        # "SCHEDULED" = date known but time not yet set (used early in scheduling cycle)
        params={"status": "SCHEDULED,TIMED", "season": resolved_season},
    )
    matches = sorted(
        body.get("matches", []),
        key=lambda m: m.get("utcDate", ""),
    )[:next_n]
    comp_name = body.get("competition", {}).get("name", "")
    return [_normalize_match(m, comp_name, league_id) for m in matches]

async def get_team_stats(team_id: int, league_id: str, season: int | None = None) -> dict:
    """
    Return aggregate statistics for one team in one competition season.

    football-data.org has no direct /teams/statistics endpoint on the free tier,
    so we reconstruct the same shape by fetching the team's finished matches
    and computing form, goals averages, and win/draw/loss totals ourselves.

    Results are cached for a few hours (see ``_CACHE_TTL_SECONDS``) since the
    same team appears in several upcoming fixtures within one refresh cycle.
    """
    cache_key = (team_id, league_id, season)
    cached = _cache_get(_team_stats_cache, cache_key)
    if cached is not None:
        return cached

    logger.info("Fetching team stats — team=%d competition=%s", team_id, league_id)
    body = await _get(
        f"/teams/{team_id}/matches",
        params={
            "competitions": league_id,
            "season":       season,
            "status":       "FINISHED",
            "limit":        38,        # Full season worth of matches
        },
    )
    matches   = body.get("matches", [])
    comp_name = league_id                  # Use code as fallback label
    stats = _compute_team_stats(team_id, matches, comp_name)
    _cache_set(_team_stats_cache, cache_key, stats)
    return stats


async def get_head_to_head(team1_id: int, team2_id: int, last: int = 10) -> list[dict]:
    """
    Return the last ``last`` head-to-head fixtures between two teams.

    football-data.org provides a direct H2H endpoint under /matches/head2head
    using a match ID as anchor. Since we don't always have one, we fall back to
    fetching team1's recent matches and filtering for team2 as opponent.

    Results are cached for a few hours (see ``_CACHE_TTL_SECONDS``) — the same
    pairing is looked up on every prediction for a fixture within a cycle.
    """
    cache_key = (team1_id, team2_id, last)
    cached = _cache_get(_h2h_cache, cache_key)
    if cached is not None:
        return cached

    logger.info("Fetching H2H — %d vs %d", team1_id, team2_id)
    body = await _get(
        f"/teams/{team1_id}/matches",
        params={"status": "FINISHED", "limit": 50},
    )
    all_matches = body.get("matches", [])

    # Keep only matches where team2 was the opponent
    h2h = [
        m for m in all_matches
        if m.get("homeTeam", {}).get("id") == team2_id
           or m.get("awayTeam", {}).get("id") == team2_id
    ][:last]

    result = [_normalize_match(m) for m in h2h]
    _cache_set(_h2h_cache, cache_key, result)
    return result


async def get_standings(league_id: str, season: int | None = None) -> list[dict]:
    """
    Return the league table for a given competition.

    Output shape mirrors API-Football: a list of row dicts each with
    "team" (id, name), "rank", "points", "goalDifference".
    """
    logger.info("Fetching standings — competition=%s season=%d", league_id, season)
    body = await _get(
        f"/competitions/{league_id}/standings",
        params={"season": season},
    )
    try:
        table = body["standings"][0]["table"]
    except (KeyError, IndexError, TypeError):
        return []

    # Normalize to API-Football row shape
    return [
        {
            "rank":            row.get("position"),
            "team":            { "id": row["team"]["id"], "name": row["team"]["name"] },
            "points":          row.get("points"),
            "goalsDiff":       row.get("goalDifference"),
            "all": {
                "played": row.get("playedGames"),
                "win":    row.get("won"),
                "draw":   row.get("draw"),
                "lose":   row.get("lost"),
            },
        }
        for row in table
    ]


def _goals(node: Any) -> tuple[int | None, int | None]:
    """Read (home, away) goals from a score node, accepting both key styles."""
    if not isinstance(node, dict):
        return None, None
    # v4 uses home/away; some documentation samples still show homeTeam/awayTeam
    home = node.get("home", node.get("homeTeam"))
    away = node.get("away", node.get("awayTeam"))
    return home, away


def outcome_from_match(match: dict) -> Literal["HOME", "DRAW", "AWAY"] | None:
    """
    Derive the 1X2 outcome of a football-data.org v4 match object.

    1X2 bets are settled on the 90-minute score. For matches that went to
    extra time or penalties, v4 puts the 90-minute score in ``regularTime``
    while ``fullTime`` also includes extra-time (and shootout) goals, so
    ``regularTime`` is preferred whenever present. Returns ``None`` when the
    match is not finished or the score is incomplete.
    """
    if match.get("status") != "FINISHED":
        return None
    score = match.get("score") or {}
    home, away = _goals(score.get("regularTime"))
    if home is None or away is None:
        home, away = _goals(score.get("fullTime"))
    if home is None or away is None:
        return None
    if home > away:
        return "HOME"
    if away > home:
        return "AWAY"
    return "DRAW"


async def get_match_outcome(fixture_id: int) -> Literal["HOME", "DRAW", "AWAY"] | None:
    """Return the 90-minute outcome of a finished match, or None if not final."""
    logger.info("Looking up result — fixture=%d", fixture_id)
    body = await _get(f"/matches/{fixture_id}")
    # v4 returns the match object at the top level; tolerate a {"match": ...} wrapper
    match = body.get("match", body) if isinstance(body, dict) else {}
    return outcome_from_match(match)


async def get_team_recent_form(team_id: int, last: int = 5) -> list[dict]:
    """
    Return the ``last`` most recent finished fixtures for a team across all competitions.

    Useful for cross-competition form when per-league data is thin.
    """
    logger.info("Fetching recent form — team=%d last=%d", team_id, last)
    body = await _get(
        f"/teams/{team_id}/matches",
        params={"status": "FINISHED", "limit": last},
    )
    matches = body.get("matches", [])
    return [_normalize_match(m) for m in matches]