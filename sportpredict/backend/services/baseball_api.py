"""
Baseball data via api-sports (v1.baseball.api-sports.io).

Same layering as football_api.py: thin fetch wrappers + an isolated
normalizer into the internal fixture shape (see multisport_common.py).

Market: 2 outcomes (moneyline, extra innings included) — MLB games always
produce a winner, so draw_prob is always 0.

Baseball is served by the cache and the public guest view, but it is not
part of the AI combos (scope: football, basketball, hockey, rugby) and has
no odds mapping in services/odds_cache.py.
"""

from __future__ import annotations

from datetime import datetime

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

SPORT = "baseball"

# League ID confirmed against api-sports /leagues (2026-11-09).
# The MLB regular season runs ~late March to early October; from November
# on, the next season's (still empty) schedule is queried.
COMPETITIONS: dict[int, Competition] = {
    1: Competition(1, "MLB", "USA", "calendar", rollover_month=11),
}

FINISHED_STATUSES = frozenset({"FT"})

# Heuristics: home field is worth only ~54% (+25 Elo); with 162 games per
# team and a very noisy sport, a small K (6) avoids overreacting.
RATING = RatingConfig(k_factor=6, home_advantage=25, allow_draw=False)


def normalize_game(raw: dict) -> dict:
    """api-sports baseball game -> internal fixture shape (scores.*.total)."""
    return _normalize_game(raw, SPORT, FINISHED_STATUSES)


def resolve_season(league_id: int, today: datetime | None = None) -> int | str:
    return _resolve_season(COMPETITIONS[league_id], today)


async def get_season_games(league_id: int, season: int | str | None = None) -> list[dict]:
    """Every game of the season for one league — 1 api-sports request."""
    return await fetch_league_games(SPORT, COMPETITIONS[league_id], normalize_game, season)


async def get_standings(league_id: int, season: int | str | None = None) -> list[dict]:
    """League table — 1 api-sports request."""
    return await fetch_league_standings(SPORT, COMPETITIONS[league_id], season)


def predict(game: dict, records: dict[int, TeamRecord]) -> dict:
    return _predict_game(game, records, RATING, SPORT)
