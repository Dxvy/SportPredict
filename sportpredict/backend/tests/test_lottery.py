"""Tests for the lottery router: Crescendo config and suggestion shape."""

from __future__ import annotations

import pytest

from routers import lottery


def test_crescendo_config():
    cfg = lottery.get_config("crescendo")
    assert (cfg.max, cfg.count, cfg.bonus_max, cfg.bonus_count) == (25, 10, None, 0)


def test_crescendo_hot_cold_cover_full_range():
    hc = lottery._hot_cold_impl("crescendo")
    assert set(hc.frequency) == {str(n) for n in range(1, 26)}
    assert len(hc.hot) == len(hc.cold) == 10
    assert not set(hc.hot) & set(hc.cold)


@pytest.mark.parametrize("strategy", ["balanced", "hot", "cold", "random"])
def test_crescendo_suggestion_is_valid_grid(strategy):
    for _ in range(20):
        s = lottery.suggest_numbers("crescendo", strategy=strategy)
        assert len(s.numbers) == 10
        assert len(set(s.numbers)) == 10
        assert all(1 <= n <= 25 for n in s.numbers)
        assert s.numbers == sorted(s.numbers)
        assert s.bonus == []


def test_adding_crescendo_keeps_existing_mock_history():
    # Crescendo is appended last so earlier lotteries keep their hot/cold sets
    names = list(lottery.LOTTERY_CONFIGS)
    assert names[-1] == "crescendo"
