"""
FastAPI router for AI combos (authenticated users only — see main.py).

Endpoints
---------
GET /api/combos    Build multi-sport combos for a requested risk level

Every input comes from existing caches, never from a live per-request call:
  football      -> precomputed rows in Supabase ``match_predictions``
                   (services/prediction_precompute.py)
  basketball,
  hockey, rugby -> services/multisport_aggregator.py
  odds          -> services/odds_cache.py (budget-guarded)
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from services.combo_builder import Leg, build_combos
from services.multisport_aggregator import upcoming_predictions
from services.odds_cache import (
    annotate_multisport_prediction,
    best_prices,
    football_sport_key,
    read_odds_or_wait,
)
from services.odds_api import calculate_edge
from services.supabase_admin import get_admin_client

logger = logging.getLogger(__name__)
router = APIRouter()

# Sports allowed in combos (tennis and baseball are out of scope).
COMBO_SPORTS = ("football", "basketball", "hockey", "rugby", "american-football", "volleyball", "handball")

_PICK_PROB_KEY = {"HOME": "home_prob", "DRAW": "draw_prob", "AWAY": "away_prob"}
_PRICE_KEY = {"HOME": "home", "DRAW": "draw", "AWAY": "away"}


class ComboLegOut(BaseModel):
    sport: str
    league: str
    match_label: str
    kickoff: str | None
    pick: Literal["HOME", "DRAW", "AWAY"]
    pick_label: str
    model_prob: float
    odds: float | None
    edge: float | None


class ComboOut(BaseModel):
    legs: list[ComboLegOut]
    combined_probability: float
    combined_odds: float | None
    risk_label: Literal["low", "medium", "high"]
    matches_target_risk: bool
    potential_payout: float | None


class CombosResponse(BaseModel):
    risk: Literal["low", "medium", "high"]
    num_legs: int
    stake: float
    sports: list[str]
    candidate_legs: int
    combos: list[ComboOut]


def _pick_label(pick: str, home: str, away: str) -> str:
    return {"HOME": home, "AWAY": away}.get(pick, "Draw")


async def _football_legs(next_days: int) -> list[Leg]:
    """Legs from precomputed football predictions kicking off within the window."""
    client = get_admin_client()
    if client is None:
        logger.warning("combos: Supabase admin client not configured — no football legs")
        return []

    now = datetime.now(timezone.utc)
    try:
        result = await run_in_threadpool(
            lambda: client.table("match_predictions")
            .select("league_id,league,home_team,away_team,kickoff_at,home_prob,draw_prob,away_prob,"
                    "prediction,bookmaker_odds,is_low_quality")
            .gte("kickoff_at", now.isoformat())
            .lte("kickoff_at", (now + timedelta(days=next_days)).isoformat())
            .execute()
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("combos: football predictions lookup failed: %s", exc)
        return []

    legs: list[Leg] = []
    odds_by_key: dict[str, list[dict]] = {}
    for row in result.data or []:
        if row.get("is_low_quality"):
            continue
        pick = row["prediction"]
        prob = float(row[_PICK_PROB_KEY[pick]]) / 100
        home, away = row["home_team"], row["away_team"]

        odds = float(row["bookmaker_odds"]) if row.get("bookmaker_odds") else None
        sport_key = football_sport_key(row["league_id"])
        if odds is None and sport_key:
            if sport_key not in odds_by_key:
                odds_by_key[sport_key] = (await read_odds_or_wait(sport_key))["data"]
            prices = best_prices(odds_by_key[sport_key], home, away, allow_draw=True, kickoff=row.get("kickoff_at"))
            odds = prices[_PRICE_KEY[pick]] if prices else None

        legs.append(Leg(
            sport="football",
            match_label=f"{home} vs {away}",
            pick=pick,
            model_prob=prob,
            odds=odds,
            edge=round(calculate_edge(prob, odds), 4) if odds else None,
            pick_label=_pick_label(pick, home, away),
            league=row.get("league") or row["league_id"],
            kickoff=row.get("kickoff_at"),
        ))
    return legs


async def _multisport_legs(sport: str, next_days: int) -> list[Leg]:
    legs: list[Leg] = []
    for item in await upcoming_predictions(sport, None, next_days):
        game = item["game"]
        pred = await annotate_multisport_prediction(sport, game, item["prediction"])
        if pred.get("is_low_quality"):
            continue
        pick = pred["prediction"]
        home, away = game["teams"]["home"]["name"], game["teams"]["away"]["name"]
        edge = pred.get("edge")
        legs.append(Leg(
            sport=sport,
            match_label=f"{home} vs {away}",
            pick=pick,
            model_prob=pred[_PICK_PROB_KEY[pick]] / 100,
            odds=pred.get("bookmaker_odds"),
            edge=edge / 100 if edge is not None else None,  # odds_api reports edge in %
            pick_label=_pick_label(pick, home, away),
            league=game["league"]["name"],
            kickoff=game["fixture"]["date"],
        ))
    return legs


@router.get("", response_model=CombosResponse, summary="Build AI combos for a risk level")
async def combos(
    sports: str = Query("football", description=f"Comma-separated, among: {', '.join(COMBO_SPORTS)}"),
    risk: Literal["low", "medium", "high"] = Query("low"),
    num_legs: int = Query(3, ge=2, le=8),
    next_days: int = Query(7, ge=1, le=14),
    stake: float = Query(10.0, gt=0, le=10_000),
    seed: int | None = Query(None, description="Set to get a different selection (Regenerate)"),
) -> CombosResponse:
    requested = [s.strip().lower() for s in sports.split(",") if s.strip()]
    unknown = [s for s in requested if s not in COMBO_SPORTS]
    if unknown or not requested:
        raise HTTPException(status_code=422, detail=f"sports must be among {', '.join(COMBO_SPORTS)}")

    legs: list[Leg] = []
    for sport in dict.fromkeys(requested):
        legs.extend(await (_football_legs(next_days) if sport == "football" else _multisport_legs(sport, next_days)))

    built = build_combos(legs, risk, num_legs, max_results=4, seed=seed)

    return CombosResponse(
        risk=risk,
        num_legs=num_legs,
        stake=stake,
        sports=requested,
        candidate_legs=len(legs),
        combos=[
            ComboOut(
                legs=[ComboLegOut(
                    sport=l.sport, league=l.league, match_label=l.match_label, kickoff=l.kickoff,
                    pick=l.pick, pick_label=l.pick_label, model_prob=round(l.model_prob, 4),
                    odds=l.odds, edge=l.edge,
                ) for l in c.legs],
                combined_probability=c.combined_probability,
                combined_odds=c.combined_odds,
                risk_label=c.risk_label,
                matches_target_risk=c.matches_target_risk,
                potential_payout=round(stake * c.combined_odds, 2) if c.combined_odds else None,
            )
            for c in built
        ],
    )
