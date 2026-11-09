"""
Ice hockey data via api-sports (v1.hockey.api-sports.io).

Same layering as football_api.py: thin fetch wrappers + an isolated
normalizer into the internal fixture shape (see multisport_common.py).

Market: 2 outcomes (moneyline, overtime and shootout included) — the NHL
always produces a winner, so draw_prob is always 0 even though a 60-minute
"regulation" market would have a draw.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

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

SPORT = "hockey"

# League ID confirmed against api-sports /leagues (2026-11-09).
COMPETITIONS: dict[int, Competition] = {
    57: Competition(57, "NHL", "USA", "start_year", rollover_month=9),
}

# "AOT" = after overtime, "AP" = after penalties (shootout).
FINISHED_STATUSES = frozenset({"FT", "AOT", "AP"})

# Heuristics: home ice is worth ~54-55% (+35 Elo); hockey results are noisy,
# so a small K (10) keeps single upsets from swinging ratings.
RATING = RatingConfig(k_factor=10, home_advantage=35, allow_draw=False)


def _shootout_winner(raw: dict) -> Literal["home", "away"] | None:
    """
    Winner of a shootout from ``periods.penalties`` ("home-away" goals), used
    only when the final score is tied (the score may exclude the shootout).
    """
    penalties = (raw.get("periods") or {}).get("penalties")
    if not penalties or "-" not in str(penalties):
        return None
    try:
        home, away = (int(x) for x in str(penalties).split("-", 1))
    except ValueError:
        return None
    if home == away:
        return None
    return "home" if home > away else "away"


def normalize_game(raw: dict) -> dict:
    """api-sports hockey game -> internal fixture shape (scores are plain ints)."""
    scores = raw.get("scores") or {}
    override = None
    if scores.get("home") is not None and scores.get("home") == scores.get("away"):
        override = _shootout_winner(raw)
    return _normalize_game(raw, SPORT, FINISHED_STATUSES, winner_override=override)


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
