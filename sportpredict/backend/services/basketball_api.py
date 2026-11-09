"""
Basketball data via api-sports (v1.basketball.api-sports.io).

Same layering as football_api.py: thin fetch wrappers + an isolated
normalizer into the internal fixture shape (see multisport_common.py), so
only this file changes if the upstream payload evolves.

Market: 2 outcomes (moneyline, overtime included) — a basketball game can't
end in a draw, so draw_prob is always 0.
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

SPORT = "basketball"

# League IDs confirmed against api-sports /leagues (2026-11-09).
COMPETITIONS: dict[int, Competition] = {
    12:  Competition(12,  "NBA",                  "USA",    "split",      rollover_month=9),
    120: Competition(120, "Euroleague",           "Europe", "start_year", rollover_month=9),
    2:   Competition(2,   "Betclic Élite (LNB)",  "France", "split",      rollover_month=9),
}

# "AOT" = after overtime; the final total includes OT, matching a moneyline.
FINISHED_STATUSES = frozenset({"FT", "AOT"})

# Heuristics: home court is worth ~60% for evenly rated teams (+70 Elo);
# K=20 lets ratings settle within ~15-20 games.
RATING = RatingConfig(k_factor=20, home_advantage=70, allow_draw=False)


def normalize_game(raw: dict) -> dict:
    """api-sports basketball game -> internal fixture shape (scores.*.total)."""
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
