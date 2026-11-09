"""Tests for services/combo_builder.py."""

from __future__ import annotations

import pytest

from services.combo_builder import (
    LOW_RISK_MIN_PROB,
    MEDIUM_RISK_MIN_PROB,
    Leg,
    build_combos,
    classify_risk,
    combined_odds,
    combined_probability,
)


def leg(i: int, prob: float, odds: float | None = 1.5) -> Leg:
    return Leg(sport="basketball", match_label=f"A{i} vs B{i}", pick="HOME", model_prob=prob, odds=odds, edge=None)


class TestClassifyRisk:
    @pytest.mark.parametrize("prob, expected", [
        (0.90, "low"), (LOW_RISK_MIN_PROB, "low"), (0.449, "medium"),
        (MEDIUM_RISK_MIN_PROB, "medium"), (0.199, "high"), (0.0, "high"),
    ])
    def test_thresholds(self, prob, expected):
        assert classify_risk(prob) == expected


class TestCombinedProbability:
    def test_empty_is_zero_not_one(self):
        assert combined_probability([]) == 0.0

    def test_product_of_legs(self):
        assert combined_probability([leg(1, 0.8), leg(2, 0.5)]) == pytest.approx(0.4)


class TestCombinedOdds:
    def test_empty_is_none(self):
        assert combined_odds([]) is None

    def test_one_missing_odds_is_none(self):
        assert combined_odds([leg(1, 0.8, 1.5), leg(2, 0.6, None)]) is None

    def test_product_rounded(self):
        assert combined_odds([leg(1, 0.8, 1.5), leg(2, 0.6, 2.0)]) == 3.0


class TestBuildCombos:
    LEGS = [leg(i, p, o) for i, (p, o) in enumerate(
        [(0.85, 1.2), (0.8, 1.3), (0.75, 1.35), (0.62, 1.7), (0.55, 1.9), (0.48, 2.2), (0.4, 2.6), (0.35, 2.9)]
    )]

    @pytest.mark.parametrize("risk", ["low", "medium", "high"])
    def test_combos_match_requested_risk(self, risk):
        combos = build_combos(self.LEGS, risk, num_legs=3)
        assert combos
        assert all(c.risk_label == risk and c.matches_target_risk for c in combos)
        assert all(len(c.legs) == 3 for c in combos)

    def test_one_leg_per_match_and_distinct_combos(self):
        combos = build_combos(self.LEGS, "medium", num_legs=3, max_results=4)
        assert len(combos) <= 4
        for c in combos:
            assert len({l.match_label for l in c.legs}) == 3
        assert len({frozenset(l.match_label for l in c.legs) for c in combos}) == len(combos)

    def test_not_enough_matches(self):
        assert build_combos(self.LEGS[:2], "low", num_legs=3) == []

    def test_falls_back_to_closest_when_target_unreachable(self):
        weak = [leg(i, 0.5) for i in range(6)]  # 3 legs -> 12.5%, always "high"
        combos = build_combos(weak, "low", num_legs=3)
        assert combos and not any(c.matches_target_risk for c in combos)

    def test_seed_is_deterministic(self):
        a = build_combos(self.LEGS, "medium", 3, seed=7)
        b = build_combos(self.LEGS, "medium", 3, seed=7)
        assert [[l.match_label for l in c.legs] for c in a] == [[l.match_label for l in c.legs] for c in b]
