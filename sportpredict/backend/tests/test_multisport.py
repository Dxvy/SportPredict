"""Tests for the api-sports normalizers, season resolution, the rule-based
(Elo) predictor, and the multisport cache's TTL / stale-while-revalidate
behaviour."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

import services.multisport_aggregator as aggregator
from services import baseball_api, basketball_api, hockey_api, rugby_api
from services.api_sports import APISportsBudgetExceeded, APISportsError
from services.multisport_common import build_team_records, resolve_season


def _raw_game(game_id, home, away, home_score, away_score, status="FT", days=-1, league=12, score_dict=False):
    date = (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()
    wrap = (lambda v: {"total": v}) if score_dict else (lambda v: v)
    return {
        "id": game_id,
        "date": date,
        "status": {"short": status, "long": status},
        "league": {"id": league, "name": "Test League", "season": 2026},
        "teams": {"home": {"id": home, "name": f"Team {home}"}, "away": {"id": away, "name": f"Team {away}"}},
        "scores": {"home": wrap(home_score), "away": wrap(away_score)},
    }


class TestNormalizers:
    def test_basketball_uses_score_totals_and_overtime_counts(self):
        g = basketball_api.normalize_game(_raw_game(1, 10, 20, 101, 99, status="AOT", score_dict=True))
        assert g["goals"] == {"home": 101, "away": 99}
        assert g["teams"]["home"]["winner"] is True
        assert g["teams"]["away"]["winner"] is False
        assert g["sport"] == "basketball"
        assert set(g) == {"fixture", "teams", "goals", "league", "sport"}

    def test_basketball_not_started_has_no_winner(self):
        g = basketball_api.normalize_game(_raw_game(1, 10, 20, None, None, status="NS", days=2, score_dict=True))
        assert g["teams"]["home"]["winner"] is None
        assert g["goals"] == {"home": None, "away": None}

    def test_hockey_shootout_winner_from_penalties(self):
        raw = _raw_game(2, 10, 20, 3, 3, status="AP", league=57)
        raw["periods"] = {"penalties": "1-2"}
        g = hockey_api.normalize_game(raw)
        assert g["teams"]["away"]["winner"] is True
        assert g["teams"]["home"]["winner"] is False

    def test_hockey_regulation_win(self):
        g = hockey_api.normalize_game(_raw_game(3, 10, 20, 4, 1, league=57))
        assert g["teams"]["home"]["winner"] is True

    def test_rugby_draw(self):
        g = rugby_api.normalize_game(_raw_game(4, 10, 20, 22, 22, league=16))
        assert g["teams"]["home"]["winner"] is False
        assert g["teams"]["away"]["winner"] is False

    def test_baseball_score_totals(self):
        g = baseball_api.normalize_game(_raw_game(5, 10, 20, 2, 5, league=1, score_dict=True))
        assert g["goals"] == {"home": 2, "away": 5}
        assert g["teams"]["away"]["winner"] is True


class TestSeasonResolution:
    def test_formats(self):
        nov = datetime(2026, 11, 9, tzinfo=timezone.utc)
        assert resolve_season(basketball_api.COMPETITIONS[12], nov) == "2026-2027"   # NBA split
        assert resolve_season(basketball_api.COMPETITIONS[120], nov) == 2026         # Euroleague
        assert resolve_season(hockey_api.COMPETITIONS[57], nov) == 2026
        assert resolve_season(rugby_api.COMPETITIONS[51], nov) == 2027               # next Six Nations
        assert resolve_season(basketball_api.COMPETITIONS[12], datetime(2027, 3, 1, tzinfo=timezone.utc)) == "2026-2027"


class TestRuleBasedPredictor:
    def _season(self, normalizer, league, n=8):
        # Team 10 beats team 30 every time; team 20 is middling.
        games = []
        for i in range(n):
            games.append(normalizer(_raw_game(100 + i, 10, 30, 3, 1, league=league, days=-(30 - i))))
            games.append(normalizer(_raw_game(200 + i, 30, 20, 1, 2, league=league, days=-(30 - i))))
        return games

    def test_two_way_sports_never_predict_a_draw(self):
        games = self._season(hockey_api.normalize_game, 57)
        records = build_team_records(games, hockey_api.RATING)
        upcoming = hockey_api.normalize_game(_raw_game(999, 10, 30, None, None, status="NS", days=1, league=57))
        pred = hockey_api.predict(upcoming, records)
        assert pred["draw_prob"] == 0
        assert pred["prediction"] == "HOME"
        assert pred["home_prob"] + pred["away_prob"] == pytest.approx(100, abs=0.2)
        assert pred["model_used"] == "rule_based_hockey"
        assert pred["is_low_quality"] is False

    def test_rugby_keeps_a_draw_probability(self):
        games = self._season(rugby_api.normalize_game, 16)
        records = build_team_records(games, rugby_api.RATING)
        upcoming = rugby_api.normalize_game(_raw_game(999, 20, 10, None, None, status="NS", days=1, league=16))
        pred = rugby_api.predict(upcoming, records)
        assert 0 < pred["draw_prob"] <= 5
        assert pred["home_prob"] + pred["draw_prob"] + pred["away_prob"] == pytest.approx(100, abs=0.2)

    def test_unknown_teams_are_low_quality(self):
        upcoming = basketball_api.normalize_game(_raw_game(1, 1, 2, None, None, status="NS", days=1, score_dict=True))
        pred = basketball_api.predict(upcoming, {})
        assert pred["is_low_quality"] is True
        assert pred["home_prob"] > 50  # only home advantage separates them


class TestAggregatorCache:
    def _stub_games(self, monkeypatch, calls):
        async def fake(league_id, season=None):
            calls.append(league_id)
            return [basketball_api.normalize_game(
                _raw_game(league_id * 10, 1, 2, None, None, status="NS", days=1, league=league_id, score_dict=True))]
        monkeypatch.setattr(basketball_api, "get_season_games", fake)

    async def test_ttl_and_stale_while_revalidate(self, monkeypatch):
        calls: list[int] = []
        self._stub_games(monkeypatch, calls)
        now = [1000.0]
        monkeypatch.setattr(aggregator, "_clock", lambda: now[0])

        await aggregator.refresh_league_games("basketball", 12)
        assert calls == [12]

        # Fresh: reads never refetch.
        data = aggregator.upcoming_fixtures("basketball", 12)
        await asyncio.sleep(0)
        assert len(data["fixtures"]) == 1 and calls == [12]

        # Past the TTL: the read returns cached data immediately and refreshes in the background.
        now[0] += aggregator.FIXTURES_TTL_SECONDS + 1
        data = aggregator.upcoming_fixtures("basketball", 12)
        assert len(data["fixtures"]) == 1
        await asyncio.gather(*aggregator._inflight.values())
        assert calls == [12, 12]

    async def test_concurrent_stale_reads_refresh_once(self, monkeypatch):
        calls: list[int] = []
        self._stub_games(monkeypatch, calls)
        for _ in range(5):
            aggregator.upcoming_fixtures("basketball", 120)
        await asyncio.gather(*aggregator._inflight.values())
        assert calls == [120]

    async def test_budget_exceeded_keeps_stale_data_and_backs_off(self, monkeypatch):
        calls: list[int] = []
        self._stub_games(monkeypatch, calls)
        now = [1000.0]
        monkeypatch.setattr(aggregator, "_clock", lambda: now[0])
        await aggregator.refresh_league_games("basketball", 12)

        async def exhausted(league_id, season=None):
            raise APISportsBudgetExceeded("basketball", 90, 90)
        monkeypatch.setattr(basketball_api, "get_season_games", exhausted)

        now[0] += aggregator.FIXTURES_TTL_SECONDS + 1
        await aggregator.refresh_league_games("basketball", 12)
        entry = aggregator._games_cache[("basketball", 12)]
        assert len(entry["data"]) == 1            # stale data still served
        assert "budget" in entry["last_error"]
        assert not aggregator._is_stale(entry)    # backing off, no retry storm

    async def test_plan_error_backs_off_for_hours(self, monkeypatch):
        # api-sports free plans reject current seasons with a 400 "plan" error.
        async def plan_error(league_id, season=None):
            raise APISportsError(400, "{'plan': 'Free plans do not have access to this season'}")
        monkeypatch.setattr(basketball_api, "get_season_games", plan_error)
        monkeypatch.setattr(aggregator, "_clock", lambda: 0.0)
        await aggregator.refresh_league_games("basketball", 12)
        entry = aggregator._games_cache[("basketball", 12)]
        assert entry["next_refresh_at"] == aggregator._CLIENT_ERROR_BACKOFF_SECONDS
        assert "plan" in entry["last_error"]

    async def test_standby_makes_no_api_calls(self, monkeypatch):
        calls: list[int] = []
        self._stub_games(monkeypatch, calls)
        monkeypatch.setattr(aggregator, "ENABLED", False)
        assert aggregator.upcoming_fixtures("basketball")["fixtures"] == []
        assert await aggregator.upcoming_predictions("hockey") == []
        await aggregator.warm_multisport_caches()
        await asyncio.sleep(0)
        assert calls == [] and aggregator._inflight == {}
