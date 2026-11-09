"""
American football (NFL) data via api-sports (v1.american-football.api-sports.io).

Same layering as football_api.py: thin fetch wrappers + an isolated
normalizer into the internal fixture shape (see multisport_common.py).

This product nests game fields differently from the other api-sports sports
(``game.id``, ``game.date.timestamp``, ``game.status``, ``game.stage``), so the
normalizer flattens them first. Pre-season games are dropped: starters
barely play, so their results would only add noise to the ratings, and
they aren't worth predicting.

Market: 2 outcomes (moneyline, overtime included). NFL regular-season ties
exist but are rare (well under 1%), and bookmakers settle them as a push,
so draw_prob is always 0.
"""

from __future__ import annotations

from datetime import datetime, timezone

from services.multisport_common import (
    Competition,
    RatingConfig,
    TeamRecord,
    fetch_league_games,
    fetch_league_standings,
    normalize_game as _normalize_game,
    predict_game as _predict_game,
    resolve_season as _resolve_season,
)

SPORT = "american-football"

# League ID confirmed against api-sports /leagues (2026-11-09). The NFL
# season label is its start year (2026 = Sept 2026 -> Feb 2027); it switches
# in March, after the Super Bowl.
COMPETITIONS: dict[int, Competition] = {
    1: Competition(1, "NFL", "USA", "start_year", rollover_month=3),
}

# "AOT" = after overtime.
FINISHED_STATUSES = frozenset({"FT", "AOT"})

_PRESEASON = "pre season"

# Heuristics: NFL home-field advantage is ~55-57% for even teams (+45 Elo);
# a 17-game season needs a fairly large K (25) for ratings to move.
RATING = RatingConfig(k_factor=25, home_advantage=45, allow_draw=False)


def _flatten(raw: dict) -> dict:
    """Map the nested ``game`` block onto the shape the other sports use."""
    game = raw.get("game") or {}
    date = game.get("date") or {}
    timestamp = date.get("timestamp")
    iso = (
        datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat()
        if timestamp is not None
        else None
    )
    return {
        "id": game.get("id"),
        "date": iso,
        "status": game.get("status") or {},
        "league": raw.get("league") or {},
        "teams": raw.get("teams") or {},
        "scores": raw.get("scores") or {},
    }


def is_preseason(raw: dict) -> bool:
    return ((raw.get("game") or {}).get("stage") or "").strip().lower() == _PRESEASON


def normalize_game(raw: dict) -> dict:
    """api-sports american-football game -> internal fixture shape (scores.*.total)."""
    return _normalize_game(_flatten(raw), SPORT, FINISHED_STATUSES)


def resolve_season(league_id: int, today: datetime | None = None) -> int | str:
    return _resolve_season(COMPETITIONS[league_id], today)


async def get_season_games(league_id: int, season: int | str | None = None) -> list[dict]:
    """Regular-season and post-season games for one league — 1 api-sports request."""
    games = await fetch_league_games(
        SPORT, COMPETITIONS[league_id], lambda raw: None if is_preseason(raw) else normalize_game(raw), season,
    )
    return [g for g in games if g is not None]


async def get_standings(league_id: int, season: int | str | None = None) -> list[dict]:
    """League table — 1 api-sports request."""
    return await fetch_league_standings(SPORT, COMPETITIONS[league_id], season)


def predict(game: dict, records: dict[int, TeamRecord]) -> dict:
    return _predict_game(game, records, RATING, SPORT)
