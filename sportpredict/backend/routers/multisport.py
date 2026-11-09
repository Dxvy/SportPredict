"""
FastAPI router for the api-sports sports (basketball, baseball, hockey,
rugby, american football, volleyball, handball). Every endpoint reads services/multisport_aggregator.py's cache —
nothing here calls api-sports directly.

Endpoints
---------
GET /api/multisport/leagues                       League registry per sport
GET /api/multisport/{sport}/predictions           Rule-based predictions
GET /api/multisport/{sport}/standings             League table (long TTL)
GET /api/multisport/status                        Cache + daily quota snapshot
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from services.api_sports import quota_status
from services.multisport_aggregator import (
    SPORT_SERVICES,
    cache_status,
    competitions,
    league_standings,
    upcoming_predictions,
)
from services.odds_cache import annotate_multisport_prediction
from services.odds_cache import cache_status as odds_cache_status

router = APIRouter()

Sport = Literal["basketball", "baseball", "hockey", "rugby", "american-football", "volleyball", "handball"]


class MultisportPrediction(BaseModel):
    fixture_id: int | None
    sport: str
    league_id: int | None
    league: str
    date: str | None
    home_team: str
    away_team: str
    home_prob: float
    draw_prob: float
    away_prob: float
    prediction: Literal["HOME", "DRAW", "AWAY"]
    confidence: int
    is_value_bet: bool = False
    bookmaker_odds: float | None = None
    edge: float | None = None
    model_used: str
    is_low_quality: bool = False
    home_form: str = ""
    away_form: str = ""


class StandingRow(BaseModel):
    rank: int | None
    group: str | None
    team_id: int | None
    team: str
    played: int | None
    points: int | None
    form: str = ""


class StandingsResponse(BaseModel):
    rows: list[StandingRow]
    updated_at: str | None


def _check_sport(sport: str) -> None:
    if sport not in SPORT_SERVICES:
        raise HTTPException(status_code=404, detail=f"Unknown sport {sport!r}")


@router.get("/leagues", summary="Configured leagues per sport")
async def leagues() -> dict[str, list[dict]]:
    return competitions()


@router.get("/status", summary="Multisport cache freshness, api-sports daily usage, odds budget")
async def status() -> dict:
    return {"cache": cache_status(), "quota": quota_status(), "odds": odds_cache_status()}


@router.get(
    "/{sport}/predictions",
    response_model=list[MultisportPrediction],
    summary="Rule-based predictions for upcoming games",
)
async def predictions(
    sport: Sport,
    league_id: int | None = Query(None, description="api-sports league id; all configured leagues if omitted"),
    next_days: int = Query(7, ge=1, le=30),
    with_odds: bool = Query(True, description="Annotate with cached bookmaker odds (only NBA, Euroleague, NHL, NFL are mapped)"),
) -> list[MultisportPrediction]:
    _check_sport(sport)
    items = await upcoming_predictions(sport, league_id, next_days)

    out: list[MultisportPrediction] = []
    for item in items:
        game, pred = item["game"], item["prediction"]
        if with_odds:
            pred = await annotate_multisport_prediction(sport, game, pred)
        out.append(MultisportPrediction(
            fixture_id=game["fixture"]["id"],
            sport=sport,
            league_id=game["league"]["id"],
            league=game["league"]["name"],
            date=game["fixture"]["date"],
            home_team=game["teams"]["home"]["name"],
            away_team=game["teams"]["away"]["name"],
            **pred,
        ))
    return out


@router.get(
    "/{sport}/standings",
    response_model=StandingsResponse,
    summary="League table for one league",
)
async def standings(sport: Sport, league_id: int = Query(...)) -> StandingsResponse:
    _check_sport(sport)
    data = await league_standings(sport, league_id)
    return StandingsResponse(
        rows=[
            StandingRow(
                rank=r["rank"], group=r["group"], team_id=r["team"]["id"], team=r["team"]["name"],
                played=r["played"], points=r["points"], form=r["form"],
            )
            for r in data["rows"]
        ],
        updated_at=data["updated_at"],
    )
