"""
Handball data via api-sports (v1.handball.api-sports.io).

Same layering as football_api.py: thin fetch wrappers + an isolated
normalizer into the internal fixture shape (see multisport_common.py).

Market: 3 outcomes — league handball games can end in a draw (roughly
8-10% in the Starligue / Bundesliga), so the predictor reserves a draw
probability that is highest for evenly rated teams. No bookmaker odds: The
Odds API has no handball competitions.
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

SPORT = "handball"

# League IDs confirmed against api-sports /leagues (2026-11-09). Seasons are
# labelled by start year (2026 = Sept 2026 -> June 2027).
COMPETITIONS: dict[int, Competition] = {
    34:  Competition(34,  "Starligue",        "France",  "start_year", rollover_month=8),
    39:  Competition(39,  "Bundesliga",       "Germany", "start_year", rollover_month=8),
    131: Competition(131, "Champions League", "Europe",  "start_year", rollover_month=8),
}

# "AET" = after extra time, "AP" = after penalties (knock-out games).
FINISHED_STATUSES = frozenset({"FT", "AET", "AP"})

# Heuristics: strong home advantage (~60%, +60 Elo); K=20 for ~30-game seasons.
RATING = RatingConfig(k_factor=20, home_advantage=60, allow_draw=True, max_draw_prob=0.10)


def normalize_game(raw: dict) -> dict:
    """api-sports handball game -> internal fixture shape (scores are plain ints)."""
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
