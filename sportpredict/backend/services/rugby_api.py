"""
Rugby union data via api-sports (v1.rugby.api-sports.io).

Same layering as football_api.py: thin fetch wrappers + an isolated
normalizer into the internal fixture shape (see multisport_common.py).

Market: 3 outcomes — a rugby union match can end in a draw (rare: roughly
2-4% of Top 14 games), so the predictor reserves a small draw probability
that is highest for evenly rated teams (``max_draw_prob``).

No bookmaker odds: The Odds API only covers Australian rugby league (NRL),
not rugby union, so these fixtures always carry bookmaker_odds = None.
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

SPORT = "rugby"

# League IDs confirmed against api-sports /leagues (2026-11-09).
COMPETITIONS: dict[int, Competition] = {
    16: Competition(16, "Top 14",        "France", "start_year", rollover_month=8),
    51: Competition(51, "Six Nations",   "Europe", "calendar",   rollover_month=4),
    54: Competition(54, "Champions Cup", "Europe", "start_year", rollover_month=8),
}

# "AET" = after extra time (knock-out games).
FINISHED_STATUSES = frozenset({"FT", "AET"})

# Heuristics: home advantage in rugby union is strong (~62% for even teams,
# +60 Elo); K=25 because seasons are short (~26 games in the Top 14).
RATING = RatingConfig(k_factor=25, home_advantage=60, allow_draw=True, max_draw_prob=0.05)


def normalize_game(raw: dict) -> dict:
    """api-sports rugby game -> internal fixture shape (scores are plain ints)."""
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
