"""
Unauthenticated (guest) endpoints: fixtures + bookmaker odds only.

Endpoints
---------
GET /api/public/leagues    League registry for every sport
GET /api/public/matches    Upcoming matches with best bookmaker odds

Guest guarantees:
- Response schemas carry no probability, prediction, edge, confidence or
  value-bet field — there is nothing to leak even by mistake.
- Data comes from caches only (fixtures_aggregator, multisport_aggregator,
  odds_cache). A stale entry may schedule one background refresh, which
  still goes through the cache's TTL, single-flight and daily/monthly
  budget guards; no guest request ever waits on, or directly makes, an
  upstream API call.
- Rate-limited per IP (GUEST_RATE_LIMIT), applied in main.py.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict

from routers.sports import list_leagues as football_leagues
from services.fixtures_aggregator import get_cached_fixtures
import services.multisport_aggregator as multisport
from services.multisport_aggregator import DRAW_SPORTS, competitions, upcoming_fixtures
from services.odds_cache import best_prices, football_sport_key, multisport_sport_key, read_odds

router = APIRouter()

PublicSport = Literal[
    "football", "basketball", "baseball", "hockey", "rugby", "american-football", "volleyball", "handball",
]

# Bound the payload and the look-ahead for the guest view.
_MAX_MATCHES = 100
_MULTISPORT_NEXT_DAYS = 14


class PublicOdds(BaseModel):
    model_config = ConfigDict(extra="forbid")

    home: float | None = None
    draw: float | None = None
    away: float | None = None


class PublicMatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    sport: str
    league_id: str
    league: str
    home_team: str
    away_team: str
    date: str | None
    status: str
    odds: PublicOdds | None = None


class PublicMatchesResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sport: str
    league: str | None
    matches: list[PublicMatch]
    updated_at: str | None
    odds_updated_at: str | None


class PublicLeague(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    country: str


def _odds_for(
    odds_entries: dict[str, dict], sport_key: str | None, home: str, away: str, allow_draw: bool, kickoff: str | None,
) -> PublicOdds | None:
    if not sport_key or sport_key not in odds_entries:
        return None
    prices = best_prices(odds_entries[sport_key]["data"], home, away, allow_draw, kickoff)
    return PublicOdds(**prices) if prices else None


def _oldest(entries: dict[str, dict]) -> str | None:
    stamps = [e["updated_at"] for e in entries.values() if e["updated_at"]]
    return min(stamps) if stamps else None


@router.get("/sports", response_model=dict[str, bool], summary="Which sports currently serve data")
async def sports() -> dict[str, bool]:
    """
    Lets the frontend show a sport as available or "bientôt" from the
    backend's data sources (ESPN_ENABLED / MULTISPORT_ENABLED), without a
    frontend redeploy: a sport is available once one of its leagues is served.
    """
    return {"football": True, **multisport.available_sports()}


@router.get("/leagues", response_model=dict[str, list[PublicLeague]], summary="Leagues per sport")
async def leagues() -> dict[str, list[PublicLeague]]:
    out: dict[str, list[PublicLeague]] = {
        "football": [
            PublicLeague(id=lg["id"], name=lg["name"], country=country)
            for country, items in (await football_leagues()).items()
            for lg in items
        ],
    }
    for sport, items in competitions().items():
        out[sport] = [PublicLeague(id=str(lg["id"]), name=lg["name"], country=lg["country"]) for lg in items]
    return out


def _football(league: str | None) -> PublicMatchesResponse:
    cache = get_cached_fixtures()
    fixtures = [f for f in cache["fixtures"] if league is None or f.get("league", {}).get("id") == league]

    # Odds credits are scarce (500/month shared with football's own
    # endpoints): a single-league view may trigger a background refresh, the
    # all-leagues view only reuses odds that are already cached.
    keys = {football_sport_key(f.get("league", {}).get("id", "")) for f in fixtures} - {None}
    odds_entries = {k: read_odds(k, refresh=league is not None) for k in keys}

    matches = []
    for f in fixtures[:_MAX_MATCHES]:
        home = f.get("teams", {}).get("home", {}).get("name", "")
        away = f.get("teams", {}).get("away", {}).get("name", "")
        code = f.get("league", {}).get("id", "")
        matches.append(PublicMatch(
            id=str(f.get("fixture", {}).get("id", "")),
            sport="football",
            league_id=code,
            league=f.get("league", {}).get("name", ""),
            home_team=home,
            away_team=away,
            date=f.get("fixture", {}).get("date"),
            status="SCHEDULED",
            odds=_odds_for(odds_entries, football_sport_key(code), home, away, allow_draw=True,
                           kickoff=f.get("fixture", {}).get("date")),
        ))
    return PublicMatchesResponse(
        sport="football", league=league, matches=matches,
        updated_at=cache["updated_at"], odds_updated_at=_oldest(odds_entries),
    )


def _multisport(sport: str, league: str | None) -> PublicMatchesResponse:
    league_id: int | None = None
    if league is not None:
        if not league.isdigit():
            raise HTTPException(status_code=422, detail="league must be a numeric league id for this sport")
        league_id = int(league)

    data = upcoming_fixtures(sport, league_id, next_days=_MULTISPORT_NEXT_DAYS)
    fixtures = data["fixtures"][:_MAX_MATCHES]

    keys = {multisport_sport_key(sport, g["league"]["id"]) for g in fixtures} - {None}
    odds_entries = {k: read_odds(k) for k in keys}

    matches = [
        PublicMatch(
            id=str(g["fixture"]["id"]),
            sport=sport,
            league_id=str(g["league"]["id"]),
            league=g["league"]["name"],
            home_team=g["teams"]["home"]["name"],
            away_team=g["teams"]["away"]["name"],
            date=g["fixture"]["date"],
            status=g["fixture"]["status"],
            odds=_odds_for(
                odds_entries, multisport_sport_key(sport, g["league"]["id"]),
                g["teams"]["home"]["name"], g["teams"]["away"]["name"], allow_draw=sport in DRAW_SPORTS,
                kickoff=g["fixture"]["date"],
            ),
        )
        for g in fixtures
    ]
    return PublicMatchesResponse(
        sport=sport, league=league, matches=matches,
        updated_at=data["updated_at"], odds_updated_at=_oldest(odds_entries),
    )


@router.get("/matches", response_model=PublicMatchesResponse, summary="Upcoming matches with bookmaker odds")
async def matches(
    sport: PublicSport = Query("football"),
    league: str | None = Query(None, description="Football competition code (e.g. PL) or api-sports league id"),
) -> PublicMatchesResponse:
    if sport == "football":
        return _football(league)
    return _multisport(sport, league)
