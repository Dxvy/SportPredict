"""
AI combo (accumulator / parlay) builder.

Takes individual "legs" — one predicted outcome per match, with the model's
probability and, when available, the best bookmaker odds — and assembles
multi-leg combos matching a requested risk level.

Independence assumption
-----------------------
The combined probability is the plain product of each leg's probability,
which assumes the legs are independent events. That is reasonable across
different matches (the builder never puts two legs from the same match in
one combo), but it ignores real-world correlations (same-league schedule
effects, shared weather, etc.) and every leg's own model error, so the
figure is an optimistic estimate rather than a calibrated probability.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Literal

RiskLevel = Literal["low", "medium", "high"]

# Combined-probability thresholds for each risk label.
LOW_RISK_MIN_PROB = 0.45      # >= 45% -> low
MEDIUM_RISK_MIN_PROB = 0.20   # 20-45% -> medium, < 20% -> high

# Legs the model itself barely favours aren't worth combining at any risk.
MIN_LEG_PROB = 0.30

# Leg probability each risk level gravitates towards when ordering candidates:
# very safe legs for "low", mid-confidence legs (higher odds) for "high".
_TARGET_LEG_PROB: dict[RiskLevel, float] = {"low": 1.0, "medium": 0.65, "high": 0.45}

# Random jitter applied to ranking when a seed is given ("regenerate").
_JITTER = 0.04


@dataclass(frozen=True)
class Leg:
    sport: str
    match_label: str            # "Home Team vs Away Team"
    pick: str                   # "HOME" | "DRAW" | "AWAY"
    model_prob: float           # 0-1
    odds: float | None          # best decimal bookmaker price, None if unavailable
    edge: float | None          # model_prob - implied prob (fraction), None without odds
    pick_label: str = ""        # human-readable pick (team name or "Draw")
    league: str = ""
    kickoff: str | None = None


@dataclass
class Combo:
    legs: list[Leg]
    combined_probability: float
    combined_odds: float | None
    risk_label: RiskLevel
    matches_target_risk: bool = field(default=True)


def leg_confidence(leg: Leg) -> float:
    """Ranking score for a leg: the model's probability, clamped to [0, 1]."""
    return min(max(leg.model_prob, 0.0), 1.0)


def combined_probability(legs: list[Leg]) -> float:
    """
    Product of leg probabilities (independence assumption, see module doc).
    An empty combo is not a bet, so it returns 0.0 rather than the empty
    product 1.0 (which would otherwise be classified as "low" risk).
    """
    if not legs:
        return 0.0
    prob = 1.0
    for leg in legs:
        prob *= leg_confidence(leg)
    return prob


def combined_odds(legs: list[Leg]) -> float | None:
    """Product of leg odds; None if the combo is empty or any leg has no odds."""
    if not legs or any(leg.odds is None for leg in legs):
        return None
    odds = 1.0
    for leg in legs:
        odds *= leg.odds
    return round(odds, 2)


def classify_risk(probability: float) -> RiskLevel:
    if probability >= LOW_RISK_MIN_PROB:
        return "low"
    if probability >= MEDIUM_RISK_MIN_PROB:
        return "medium"
    return "high"


def _distance_from_target(prob: float, target: RiskLevel) -> float:
    """0 when ``prob`` falls in the target band, else how far outside it is."""
    low, high = {
        "low": (LOW_RISK_MIN_PROB, 1.0),
        "medium": (MEDIUM_RISK_MIN_PROB, LOW_RISK_MIN_PROB),
        "high": (0.0, MEDIUM_RISK_MIN_PROB),
    }[target]
    if prob < low:
        return low - prob
    if prob >= high and target != "low":
        return prob - high
    return 0.0


def build_combos(
    legs: list[Leg],
    target_risk: RiskLevel,
    num_legs: int,
    max_results: int = 4,
    seed: int | None = None,
) -> list[Combo]:
    """
    Greedily assemble up to ``max_results`` distinct ``num_legs``-leg combos.

    Candidates are ordered by closeness to the risk level's preferred leg
    probability (safest first for "low", ~45% legs for "high"). Each combo
    starts from a different seed leg and is filled greedily from the top of
    that ordering, at most one leg per match. Only combos landing in the
    target band are returned; if none do, the closest ones are returned
    instead, flagged ``matches_target_risk = False`` so the caller can say so.
    """
    if num_legs < 1 or max_results < 1:
        return []

    rng = random.Random(seed) if seed is not None else None
    target_prob = _TARGET_LEG_PROB[target_risk]

    def sort_key(leg: Leg) -> tuple[float, float]:
        jitter = rng.uniform(-_JITTER, _JITTER) if rng else 0.0
        return (abs(leg_confidence(leg) - target_prob) + jitter, -(leg.odds or 0.0))

    candidates = sorted((l for l in legs if leg_confidence(l) >= MIN_LEG_PROB), key=sort_key)
    if len({l.match_label for l in candidates}) < num_legs:
        return []

    combos: list[Combo] = []
    seen: set[frozenset[tuple[str, str]]] = set()

    for start in candidates:
        chosen = [start]
        matches = {start.match_label}
        for leg in candidates:
            if len(chosen) == num_legs:
                break
            if leg.match_label not in matches:
                chosen.append(leg)
                matches.add(leg.match_label)
        if len(chosen) < num_legs:
            continue

        signature = frozenset((l.match_label, l.pick) for l in chosen)
        if signature in seen:
            continue
        seen.add(signature)

        prob = combined_probability(chosen)
        risk = classify_risk(prob)
        combos.append(Combo(
            legs=chosen,
            combined_probability=round(prob, 4),
            combined_odds=combined_odds(chosen),
            risk_label=risk,
            matches_target_risk=risk == target_risk,
        ))

    def rank(c: Combo) -> tuple[float, float]:
        # In band first; then safest for "low", best payout otherwise.
        tiebreak = -c.combined_probability if target_risk == "low" else -(c.combined_odds or 0.0)
        return (_distance_from_target(c.combined_probability, target_risk), tiebreak)

    combos.sort(key=rank)
    in_band = [c for c in combos if c.matches_target_risk]
    return (in_band or combos)[:max_results]
