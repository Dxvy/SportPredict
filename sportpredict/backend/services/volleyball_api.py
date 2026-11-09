"""
Volleyball data via api-sports (v1.volleyball.api-sports.io).

Same layering as football_api.py: thin fetch wrappers + an isolated
normalizer into the internal fixture shape (see multisport_common.py).

``scores`` are sets won (e.g. 3-2), which is all the Elo predictor needs.

Market: 2 outcomes — a volleyball match always ends with a winner (best of
five sets), so draw_prob is always 0. No bookmaker odds: The Odds API has no
volleyball competitions.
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

SPORT = "volleyball"

# League IDs confirmed against api-sports /leagues (2026-11-09). Seasons are
# labelled by start year (2026 = Oct 2026 -> spring 2027).
COMPETITIONS: dict[int, Competition] = {
    63:  Competition(63,  "Ligue A",          "France", "start_year", rollover_month=9),
    97:  Competition(97,  "SuperLega",        "Italy",  "start_year", rollover_month=9),
    113: Competition(113, "PlusLiga",         "Poland", "start_year", rollover_month=9),
    248: Competition(248, "Champions League", "Europe", "start_year", rollover_month=9),
}

FINISHED_STATUSES = frozenset({"FT"})

# Heuristics: home advantage in volleyball is modest (~57%, +50 Elo); K=20
# for seasons of ~20-30 matches.
RATING = RatingConfig(k_factor=20, home_advantage=50, allow_draw=False)


def normalize_game(raw: dict) -> dict:
    """api-sports volleyball game -> internal fixture shape (scores are sets won)."""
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
