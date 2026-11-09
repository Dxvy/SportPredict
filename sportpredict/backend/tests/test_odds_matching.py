"""Tests for football odds: competition-code mapping and team-name matching
between football-data.org and The Odds API (services/odds_api.py)."""

from __future__ import annotations

import pytest

import services.odds_cache as odds_cache
from services.fixtures_aggregator import ALL_LEAGUE_CODES
from services.odds_api import LEAGUE_TO_ODDS_KEY, find_match_odds


def event(home: str, away: str, commence: str = "2026-11-22T15:00:00Z") -> dict:
    return {"home_team": home, "away_team": away, "commence_time": commence, "bookmakers": []}


def test_every_supported_competition_code_is_mapped():
    # Regression: the map used legacy API-Football int IDs, so codes like "PL" never matched.
    assert set(ALL_LEAGUE_CODES) <= set(LEAGUE_TO_ODDS_KEY)
    assert all(key.startswith("soccer_") for key in LEAGUE_TO_ODDS_KEY.values())


@pytest.mark.parametrize("ours, theirs", [
    ("FC Bayern München", "Bayern Munich"),
    ("Paris Saint-Germain FC", "Paris Saint Germain"),
    ("Brighton & Hove Albion FC", "Brighton and Hove Albion"),
    ("FC Internazionale Milano", "Inter Milan"),
    ("Club Atlético de Madrid", "Atletico Madrid"),
    ("1. FC Köln", "FC Koln"),
    ("PSV", "PSV Eindhoven"),
    ("Manchester City FC", "Manchester City"),
])
def test_name_variants_match(ours, theirs):
    odds = [event(theirs, "Some Opponent"), event("Unrelated Club", "Other Side")]
    assert find_match_odds(odds, ours, "Some Opponent FC") is odds[0]


@pytest.mark.parametrize("ours, wrong", [
    ("AC Milan", "Inter Milan"),
    ("Real Madrid CF", "Atletico Madrid"),
    ("Manchester United FC", "Manchester City"),
])
def test_rival_clubs_do_not_match(ours, wrong):
    assert find_match_odds([event(wrong, "Arsenal")], ours, "Arsenal FC") is None


def test_exact_pairing_beats_partial_one():
    odds = [event("Manchester City", "Arsenal"), event("Manchester United", "Arsenal")]
    assert find_match_odds(odds, "Manchester United FC", "Arsenal FC") is odds[1]


def test_kickoff_excludes_same_pairing_in_another_round():
    odds = [event("Lyon", "Marseille", "2026-12-20T20:00:00Z")]
    assert find_match_odds(odds, "Olympique Lyonnais", "Olympique de Marseille", "2026-11-22T20:00:00Z") is None
    assert find_match_odds(odds, "Lyon", "Marseille", "2026-12-20T19:00:00Z") is odds[0]


def test_kickoff_lets_one_strong_side_carry_a_weak_one():
    # "Sporting Clube de Portugal" vs "Sporting Lisbon" is weak alone, fine on the same date.
    odds = [event("FC Porto", "Sporting Lisbon", "2026-11-22T20:30:00Z")]
    assert find_match_odds(odds, "FC Porto", "Sporting Clube de Portugal", "2026-11-22T20:30:00Z") is odds[0]
    assert find_match_odds(odds, "FC Porto", "Sporting Clube de Portugal") is None


async def test_football_odds_go_through_the_cache(monkeypatch):
    calls: list[str] = []

    async def fake_get_odds(sport_key, regions="eu", markets="h2h"):
        calls.append(sport_key)
        return [event("Arsenal", "Chelsea")]

    monkeypatch.setattr(odds_cache, "get_odds", fake_get_odds)
    first = await odds_cache.football_league_odds("PL")
    second = await odds_cache.football_league_odds("PL")
    assert first == second and len(first) == 1
    assert calls == ["soccer_epl"]  # second read served from cache
    assert await odds_cache.football_league_odds("XYZ") == []


async def test_out_of_season_competition_backs_off_for_a_full_ttl(monkeypatch):
    from services.odds_api import OddsAPIError

    async def not_found(sport_key, regions="eu", markets="h2h"):
        raise OddsAPIError(404, "Unknown sport")

    now = [100.0]
    monkeypatch.setattr(odds_cache, "_clock", lambda: now[0])
    monkeypatch.setattr(odds_cache, "get_odds", not_found)
    await odds_cache.refresh_odds("soccer_fifa_world_cup")
    entry = odds_cache._cache["soccer_fifa_world_cup"]
    assert entry["next_refresh_at"] == pytest.approx(100.0 + odds_cache.ODDS_CACHE_TTL_SECONDS)
