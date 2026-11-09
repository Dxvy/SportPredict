"""
Shared building blocks for the api-sports based services (basketball,
baseball, hockey, rugby): season resolution, game/standings normalization
into the internal fixture shape, locally computed team records, and the
rule-based (Elo) predictor.

Internal fixture shape — the same keys football_api._normalize_match()
produces, so downstream code can treat every sport alike:

    {
      "fixture": {"id": int, "date": str, "status": str, "status_long": str},
      "teams": {
        "home": {"id": int, "name": str, "winner": bool | None},
        "away": {"id": int, "name": str, "winner": bool | None},
      },
      "goals":  {"home": int | None, "away": int | None},   # final score
      "league": {"id": int, "name": str, "season": int | str},
      "sport":  str,
    }

Why a rule-based model
----------------------
There is no trained XGBoost model for these sports (no historical training
set yet), so predictions come from a transparent Elo rating built from the
current season's results only — one /games call per league gives every
result needed, instead of per-team API calls. Outputs are labelled
``model_used = "rule_based_<sport>"`` so nobody mistakes them for the
football ML model.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Literal

# api-sports status codes for a game that hasn't started yet.
UPCOMING_STATUSES = frozenset({"NS", "TBD"})

# Elo baseline every team starts the season from.
_ELO_BASE = 1500.0

# Below this many finished games, a team's rating is mostly noise.
_LOW_QUALITY_MIN_GAMES = 5

SeasonFormat = Literal["split", "start_year", "calendar"]


@dataclass(frozen=True)
class Competition:
    """
    A league we track, with how api-sports labels its seasons.

    season_format:
      "split"      -> "2026-2027" (NBA, LNB), switches at ``rollover_month``
      "start_year" -> 2026 for the 2026/27 season (Euroleague, NHL, Top 14)
      "calendar"   -> the calendar year the season is played in; from
                      ``rollover_month`` on, the next year's edition is used
                      (Six Nations in February, MLB from spring)
    """

    id: int | None          # None = TODO placeholder, never queried
    name: str
    country: str
    season_format: SeasonFormat
    rollover_month: int


@dataclass(frozen=True)
class RatingConfig:
    """Per-sport Elo tuning. Values are heuristics, documented per sport module."""

    k_factor: float
    home_advantage: float      # Elo points added to the home side
    allow_draw: bool           # False -> 2-way market (moneyline, OT included)
    max_draw_prob: float = 0.0 # draw probability for a perfectly even match


def resolve_season(comp: Competition, today: datetime | None = None) -> int | str:
    """Return the api-sports ``season`` parameter for ``comp`` at ``today``."""
    now = today or datetime.now(timezone.utc)
    if comp.season_format == "calendar":
        return now.year + 1 if now.month >= comp.rollover_month else now.year
    start = now.year if now.month >= comp.rollover_month else now.year - 1
    if comp.season_format == "split":
        return f"{start}-{start + 1}"
    return start


# ---------------------------------------------------------------------------
# Normalizers
# ---------------------------------------------------------------------------

def score_value(raw: Any) -> int | None:
    """
    Final score from an api-sports score field: a plain int (hockey, rugby)
    or a breakdown dict with a ``total`` key (basketball, baseball).
    """
    if isinstance(raw, dict):
        raw = raw.get("total")
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def normalize_game(
    raw: dict,
    sport: str,
    finished_statuses: frozenset[str],
    winner_override: Literal["home", "away"] | None = None,
) -> dict:
    """
    Convert an api-sports /games item into the internal fixture shape.

    ``winner`` flags stay None until the game is finished. A finished game
    with equal scores is a draw (both False) unless ``winner_override`` says
    otherwise — e.g. a hockey shootout whose score doesn't include the
    decisive goal.
    """
    status = raw.get("status") or {}
    short = status.get("short") or ""
    teams = raw.get("teams") or {}
    scores = raw.get("scores") or {}
    league = raw.get("league") or {}

    home_g = score_value(scores.get("home"))
    away_g = score_value(scores.get("away"))

    home_winner: bool | None = None
    away_winner: bool | None = None
    if short in finished_statuses and home_g is not None and away_g is not None:
        if winner_override == "home" or (winner_override is None and home_g > away_g):
            home_winner, away_winner = True, False
        elif winner_override == "away" or (winner_override is None and away_g > home_g):
            home_winner, away_winner = False, True
        else:
            home_winner, away_winner = False, False

    return {
        "fixture": {
            "id": raw.get("id"),
            "date": raw.get("date"),
            "status": short,
            "status_long": status.get("long") or "",
        },
        "teams": {
            "home": {
                "id": (teams.get("home") or {}).get("id"),
                "name": (teams.get("home") or {}).get("name", ""),
                "winner": home_winner,
            },
            "away": {
                "id": (teams.get("away") or {}).get("id"),
                "name": (teams.get("away") or {}).get("name", ""),
                "winner": away_winner,
            },
        },
        "goals": {"home": home_g, "away": away_g},
        "league": {
            "id": league.get("id"),
            "name": league.get("name", ""),
            "season": league.get("season"),
        },
        "sport": sport,
    }


def normalize_standings(response: list) -> list[dict]:
    """
    Flatten an api-sports /standings ``response`` (a list of groups, each a
    list of rows) into simple rows. Only fields shared by every sport are
    kept; anything sport-specific stays out of the internal shape.
    """
    rows: list[dict] = []
    groups = response if response and isinstance(response[0], list) else [response]
    for group in groups:
        for row in group or []:
            team = row.get("team") or {}
            games = row.get("games") or {}
            points = row.get("points")
            rows.append({
                "rank": row.get("position"),
                "group": (row.get("group") or {}).get("name"),
                "team": {"id": team.get("id"), "name": team.get("name", "")},
                "played": games.get("played"),
                # Basketball reports points as {"for", "against"}, other
                # sports as league points — only keep the latter.
                "points": points if isinstance(points, int) else None,
                "form": row.get("form") or "",
            })
    return rows


def is_finished(game: dict) -> bool:
    return game["teams"]["home"]["winner"] is not None


def is_upcoming(game: dict, now: datetime | None = None) -> bool:
    if game["fixture"]["status"] not in UPCOMING_STATUSES:
        return False
    kickoff = parse_date(game["fixture"]["date"])
    return kickoff is not None and kickoff >= (now or datetime.now(timezone.utc))


def parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# Local team records + Elo — computed from one season of games, the same
# idea as football_api._compute_team_stats (no per-team API calls).
# ---------------------------------------------------------------------------

@dataclass
class TeamRecord:
    rating: float = _ELO_BASE
    played: int = 0
    wins: int = 0
    draws: int = 0
    losses: int = 0
    points_for: int = 0
    points_against: int = 0
    form: str = ""  # most recent last, max 5 chars (W/D/L)

    def _push_form(self, result: str) -> None:
        self.form = (self.form + result)[-5:]


def _expected_home(home: float, away: float, home_advantage: float) -> float:
    return 1.0 / (1.0 + math.pow(10.0, -((home + home_advantage) - away) / 400.0))


def build_team_records(games: list[dict], cfg: RatingConfig) -> dict[int, TeamRecord]:
    """Replay finished games chronologically into Elo ratings + W/D/L records."""
    records: dict[int, TeamRecord] = {}
    finished = sorted((g for g in games if is_finished(g)), key=lambda g: g["fixture"]["date"] or "")

    for g in finished:
        home_id = g["teams"]["home"]["id"]
        away_id = g["teams"]["away"]["id"]
        if home_id is None or away_id is None:
            continue
        home = records.setdefault(home_id, TeamRecord())
        away = records.setdefault(away_id, TeamRecord())

        if g["teams"]["home"]["winner"]:
            actual, home_res, away_res = 1.0, "W", "L"
            home.wins += 1; away.losses += 1
        elif g["teams"]["away"]["winner"]:
            actual, home_res, away_res = 0.0, "L", "W"
            home.losses += 1; away.wins += 1
        else:
            actual, home_res, away_res = 0.5, "D", "D"
            home.draws += 1; away.draws += 1

        expected = _expected_home(home.rating, away.rating, cfg.home_advantage)
        delta = cfg.k_factor * (actual - expected)
        home.rating += delta
        away.rating -= delta

        home_g = g["goals"]["home"] or 0
        away_g = g["goals"]["away"] or 0
        home.played += 1; away.played += 1
        home.points_for += home_g; home.points_against += away_g
        away.points_for += away_g; away.points_against += home_g
        home._push_form(home_res); away._push_form(away_res)

    return records


def predict_game(game: dict, records: dict[int, TeamRecord], cfg: RatingConfig, sport: str) -> dict:
    """
    Predict one upcoming game from precomputed team records.

    Output mirrors services/prediction.predict_match(): probabilities are
    percentages (0-100), ``prediction`` is HOME/DRAW/AWAY, ``confidence`` is
    the winning probability rounded to an int.
    """
    home = records.get(game["teams"]["home"]["id"], TeamRecord())
    away = records.get(game["teams"]["away"]["id"], TeamRecord())

    p_home = _expected_home(home.rating, away.rating, cfg.home_advantage)
    p_away = 1.0 - p_home
    p_draw = 0.0
    if cfg.allow_draw:
        # Draws are most likely between evenly matched sides and fade as the
        # rating gap grows; the remaining mass is split pro rata.
        p_draw = cfg.max_draw_prob * (1.0 - abs(p_home - p_away))
        p_home *= 1.0 - p_draw
        p_away *= 1.0 - p_draw

    probs = {"HOME": p_home, "DRAW": p_draw, "AWAY": p_away}
    prediction = max(probs, key=probs.get)

    return {
        "home_prob": round(p_home * 100, 1),
        "draw_prob": round(p_draw * 100, 1),
        "away_prob": round(p_away * 100, 1),
        "prediction": prediction,
        "confidence": int(round(probs[prediction] * 100)),
        "model_used": f"rule_based_{sport}",
        "is_low_quality": min(home.played, away.played) < _LOW_QUALITY_MIN_GAMES,
        "home_form": home.form,
        "away_form": away.form,
        "is_value_bet": False,
        "bookmaker_odds": None,
        "edge": None,
    }


# ---------------------------------------------------------------------------
# Fetch helpers — exactly one api-sports call per league per helper
# ---------------------------------------------------------------------------

async def fetch_league_games(sport: str, comp: Competition, normalizer, season: int | str | None = None) -> list[dict]:
    """All games of ``comp``'s season (finished and upcoming) in one call."""
    from services.api_sports import api_sports_get

    if comp.id is None:
        return []
    body = await api_sports_get(sport, "/games", {
        "league": comp.id,
        "season": season if season is not None else resolve_season(comp),
    })
    return [normalizer(raw) for raw in body.get("response") or []]


async def fetch_league_standings(sport: str, comp: Competition, season: int | str | None = None) -> list[dict]:
    """The league table for ``comp``'s season in one call."""
    from services.api_sports import api_sports_get

    if comp.id is None:
        return []
    body = await api_sports_get(sport, "/standings", {
        "league": comp.id,
        "season": season if season is not None else resolve_season(comp),
    })
    return normalize_standings(body.get("response") or [])
