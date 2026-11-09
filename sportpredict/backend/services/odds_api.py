"""
The Odds API wrapper — bookmaker odds fetching and value bet detection.

Docs: https://the-odds-api.com/liveapi/guides/v4/

Value bet definition
--------------------
A value bet exists when our model assigns a higher probability to an outcome
than the bookmaker's implied probability (1 / decimal_odds).
An "edge" of 0.05 means we believe the true probability is 5 percentage points
higher than the market price — enough to expect long-run profit at that stake.
"""

from __future__ import annotations

import logging
import os
import re
import unicodedata
from datetime import datetime, timezone
from typing import Literal

import httpx
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

_API_KEY = os.getenv("ODDS_API_KEY", "")
_BASE_URL = "https://api.the-odds-api.com/v4"
_TIMEOUT = httpx.Timeout(10.0, connect=5.0)

# ---------------------------------------------------------------------------
# Mapping: football-data.org competition code -> The Odds API sport key.
# The rest of the app identifies competitions by football-data.org code
# ("PL", "FL1", ...). This map used to be keyed by legacy API-Football numeric
# IDs (39, 61, ...), so every lookup missed and no football odds were ever
# fetched.
# ---------------------------------------------------------------------------
LEAGUE_TO_ODDS_KEY: dict[str, str] = {
    "PL":  "soccer_epl",                        # England — Premier League
    "ELC": "soccer_efl_champ",                  # England — Championship
    "FL1": "soccer_france_ligue_one",           # France  — Ligue 1
    "PD":  "soccer_spain_la_liga",              # Spain   — La Liga
    "BL1": "soccer_germany_bundesliga",         # Germany — Bundesliga
    "SA":  "soccer_italy_serie_a",              # Italy   — Serie A
    "PPL": "soccer_portugal_primeira_liga",     # Portugal — Primeira Liga
    "DED": "soccer_netherlands_eredivisie",     # Netherlands — Eredivisie
    "BSA": "soccer_brazil_campeonato",          # Brazil  — Série A
    "CL":  "soccer_uefa_champs_league",         # UEFA Champions League
    "EC":  "soccer_uefa_european_championship", # UEFA European Championship
    "WC":  "soccer_fifa_world_cup",             # FIFA World Cup
}


class OddsAPIError(Exception):
    """Raised when The Odds API returns an unexpected status or error."""

    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        super().__init__(f"Odds API error {status_code}: {detail}")


# ---------------------------------------------------------------------------
# Network helpers
# ---------------------------------------------------------------------------

async def _get(path: str, params: dict) -> list | dict:
    """Issue a GET request to the Odds API and return the parsed JSON body."""
    url = f"{_BASE_URL}{path}"
    params["apiKey"] = _API_KEY

    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        response = await client.get(url, params=params)

    if response.status_code == 422:
        # 422 means the sport key or region is invalid — surface a clear error
        raise OddsAPIError(422, f"Invalid params for {path}: {response.text[:200]}")
    if response.status_code != 200:
        raise OddsAPIError(response.status_code, response.text[:200])

    return response.json()


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

async def get_odds(
    sport_key: str,
    regions: str = "eu",
    markets: str = "h2h",
) -> list[dict]:
    """
    Return upcoming match odds for a given sport key and region.

    ``regions`` can be "eu", "uk", "us", "au" (comma-separated for multiple).
    ``markets`` is "h2h" (1X2), "spreads", or "totals".

    Each item in the returned list is a match with a nested list of bookmakers.
    Typical response structure::

        [
          {
            "id": "...",
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "bookmakers": [
              {
                "key": "bet365",
                "markets": [
                  {
                    "key": "h2h",
                    "outcomes": [
                      {"name": "Arsenal",  "price": 2.10},
                      {"name": "Chelsea",  "price": 3.40},
                      {"name": "Draw",     "price": 3.20}
                    ]
                  }
                ]
              }
            ]
          }
        ]
    """
    logger.info("Fetching odds — sport=%s regions=%s", sport_key, regions)
    return await _get(
        f"/sports/{sport_key}/odds",
        params={"regions": regions, "markets": markets, "oddsFormat": "decimal"},
    )


async def get_league_odds(league_id: str, regions: str = "eu") -> list[dict]:
    """
    Convenience wrapper: look up the sport key for a competition code (e.g.
    "PL") and fetch odds live. Each call costs one credit — request-time
    callers should go through services/odds_cache.py instead.

    Returns an empty list if the competition is not mapped to an Odds API key.
    """
    sport_key = LEAGUE_TO_ODDS_KEY.get(league_id)
    if not sport_key:
        logger.warning("No Odds API sport key mapped for league_id=%s", league_id)
        return []
    return await get_odds(sport_key, regions=regions)


# Tokens that carry no identity ("FC Porto" vs "Porto", "Club Atlético de
# Madrid" vs "Atletico Madrid"). "ac"/"inter"/"real" are deliberately kept:
# they are what distinguishes AC Milan from Inter, Real from Atlético.
_NAME_STOPWORDS = frozenset({
    "fc", "afc", "cf", "sc", "cd", "ud", "sv", "fk", "sk", "club", "clube", "de", "del", "da", "do", "the",
    "and", "calcio", "football", "futebol", "1", "04", "05", "29", "1899", "1900", "1909", "1846", "1913",
})

# Same club, different spelling between football-data.org and The Odds API.
_NAME_ALIASES = {
    "munchen": "munich", "internazionale": "inter", "milano": "milan",
    "lisboa": "lisbon", "koln": "cologne", "saint": "st",
}

# A bookmaker event within this many hours of our kickoff is the same match.
_KICKOFF_TOLERANCE_HOURS = 36


def _name_tokens(name: str) -> frozenset[str]:
    """Normalize a team name into identity tokens (accents, punctuation, suffixes removed)."""
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    words = re.sub(r"[^a-z0-9]+", " ", ascii_name.replace("&", " and ")).split()
    return frozenset(_NAME_ALIASES.get(w, w) for w in words if w not in _NAME_STOPWORDS)


def _name_similarity(a: str, b: str) -> float:
    """1.0 same tokens, 0.8 one name contained in the other ("PSV" / "PSV Eindhoven"), else Jaccard."""
    ta, tb = _name_tokens(a), _name_tokens(b)
    if not ta or not tb:
        return 0.0
    if ta == tb:
        return 1.0
    if ta <= tb or tb <= ta:
        return 0.8
    return len(ta & tb) / len(ta | tb)


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def find_match_odds(
    odds_list: list[dict],
    home_team: str,
    away_team: str,
    kickoff: str | None = None,
) -> dict | None:
    """
    Return the odds event for ``home_team`` vs ``away_team``, or ``None``.

    Names differ between data sources ("FC Bayern München" vs "Bayern
    Munich", "Paris Saint-Germain FC" vs "Paris Saint Germain"), so both
    sides are compared on normalized name tokens and the best-scoring event
    wins. Both teams must reasonably match (score >= 0.5 each).

    When ``kickoff`` (ISO datetime) is given, events whose ``commence_time``
    is more than 36 h away are ignored — that stops a fixture from borrowing
    the odds of the same pairing in another round, and lets a near-certain
    match on one side carry a weaker match on the other (a team can't play
    twice in the same window).
    """
    target = _parse_time(kickoff)
    best: tuple[float, dict] | None = None

    for match in odds_list:
        dated = False
        if target is not None:
            commence = _parse_time(match.get("commence_time"))
            if commence is not None:
                if abs((commence - target).total_seconds()) > _KICKOFF_TOLERANCE_HOURS * 3600:
                    continue
                dated = True

        home_score = _name_similarity(home_team, match.get("home_team", ""))
        away_score = _name_similarity(away_team, match.get("away_team", ""))
        confident = home_score >= 0.5 and away_score >= 0.5
        same_slot = dated and max(home_score, away_score) >= 0.8 and min(home_score, away_score) > 0
        if not (confident or same_slot):
            continue

        score = home_score + away_score
        if best is None or score > best[0]:
            best = (score, match)

    return best[1] if best else None


def extract_best_odds(match_odds: dict, outcome: str) -> float | None:
    """
    Find the highest decimal odds offered by any bookmaker for a given outcome.

    ``outcome`` should be "home", "draw", or "away".
    Returns ``None`` if no matching outcome is found.

    We use the *best* available odds (rather than an average) because that's
    the odds a bettor would actually get, and therefore the correct denominator
    for the value bet edge calculation.
    """
    # Map our outcome label to the name the Odds API uses
    home_name = match_odds.get("home_team", "")
    away_name = match_odds.get("away_team", "")
    outcome_name_map = {
        "home": home_name,
        "draw": "Draw",
        "away": away_name,
    }
    target_name = outcome_name_map.get(outcome.lower(), "")
    if not target_name:
        return None

    best_price: float | None = None
    for bookmaker in match_odds.get("bookmakers", []):
        for market in bookmaker.get("markets", []):
            if market.get("key") != "h2h":
                continue
            for o in market.get("outcomes", []):
                if o.get("name", "").lower() == target_name.lower():
                    price = float(o["price"])
                    if best_price is None or price > best_price:
                        best_price = price

    return best_price


# ---------------------------------------------------------------------------
# Value bet detection
# ---------------------------------------------------------------------------

def calculate_edge(model_prob: float, decimal_odds: float) -> float:
    """
    Return the edge of a bet as a fraction.

    edge = model_probability − implied_probability
           where implied_probability = 1 / decimal_odds

    Positive edge means the model thinks the bet is underpriced by the market.
    A rule of thumb: edge > 0.05 is worth considering.
    """
    if decimal_odds <= 1.0:
        # Odds ≤ 1.0 are invalid (guaranteed loss)
        return -1.0
    implied = 1.0 / decimal_odds
    return model_prob - implied


def detect_value_bet(
    model_prob: float,
    decimal_odds: float,
    threshold: float = 0.05,
) -> bool:
    """
    Return True when the edge exceeds ``threshold``.

    Default threshold of 5 % is a conservative starting point.
    Increase it to reduce false positives at the cost of fewer signals.
    """
    return calculate_edge(model_prob, decimal_odds) > threshold


def annotate_with_value_bets(
    prediction: dict,
    match_odds: dict | None,
    threshold: float = 0.05,
) -> dict:
    """
    Enrich a prediction dict with value bet information.

    Looks at the predicted outcome, finds the best bookmaker odds for that
    outcome, and marks ``is_value_bet = True`` when the edge is positive.
    Also adds ``bookmaker_odds`` and ``edge`` keys to the returned dict.

    If ``match_odds`` is None (odds not available), returns the prediction
    unchanged with ``is_value_bet = False``.
    """
    outcome = prediction.get("prediction", "HOME")  # "HOME" | "DRAW" | "AWAY"
    outcome_key = outcome.lower()  # maps to "home" | "draw" | "away"

    if match_odds is None:
        return {**prediction, "is_value_bet": False, "bookmaker_odds": None, "edge": None}

    best_odds = extract_best_odds(match_odds, outcome_key)
    if best_odds is None:
        return {**prediction, "is_value_bet": False, "bookmaker_odds": None, "edge": None}

    # Convert our probability (0–100) back to a fraction for edge calculation
    model_prob_map = {
        "HOME": prediction.get("home_prob", 0) / 100,
        "DRAW": prediction.get("draw_prob", 0) / 100,
        "AWAY": prediction.get("away_prob", 0) / 100,
    }
    model_prob = model_prob_map.get(outcome, 0.0)
    edge = calculate_edge(model_prob, best_odds)

    return {
        **prediction,
        "is_value_bet":    detect_value_bet(model_prob, best_odds, threshold),
        "bookmaker_odds":  best_odds,
        "edge":            round(edge * 100, 2),  # expressed as percentage
    }
