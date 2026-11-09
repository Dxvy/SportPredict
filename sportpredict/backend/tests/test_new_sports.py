"""Tests for the american football, volleyball and handball services, built
on trimmed copies of real api-sports /games payloads (season 2024), plus the
public /sports availability endpoint."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import services.multisport_aggregator as aggregator
from services import american_football_api, handball_api, volleyball_api
from services.multisport_common import build_team_records, resolve_season
from datetime import datetime, timezone

NFL_GAME = {
    "game": {
        "id": 13146, "stage": "Regular Season", "week": "Week 1",
        "date": {"timezone": "UTC", "date": "2024-09-06", "time": "00:20", "timestamp": 1725582000},
        "status": {"short": "FT", "long": "Finished", "timer": None},
    },
    "league": {"id": 1, "name": "NFL", "season": "2024"},
    "teams": {"home": {"id": 16, "name": "Chicago Bears"}, "away": {"id": 26, "name": "Houston Texans"}},
    "scores": {"home": {"quarter_1": 0, "overtime": None, "total": 21},
               "away": {"quarter_1": 3, "overtime": None, "total": 17}},
}

VOLLEY_GAME = {
    "id": 172353, "date": "2024-09-27T18:00:00+00:00", "status": {"long": "Finished", "short": "FT"},
    "league": {"id": 63, "name": "Ligue A", "season": 2024},
    "teams": {"home": {"id": 472, "name": "Cannes"}, "away": {"id": 3636, "name": "St. Nazaire"}},
    "scores": {"home": 3, "away": 2},
}

HANDBALL_DRAW = {
    "id": 164172, "date": "2024-09-06T18:00:00+00:00", "status": {"long": "Finished", "short": "FT"},
    "league": {"id": 34, "name": "Starligue", "season": 2024},
    "teams": {"home": {"id": 250, "name": "Aix"}, "away": {"id": 253, "name": "Creteil"}},
    "scores": {"home": 25, "away": 25},
}


class TestAmericanFootball:
    def test_nested_game_block_is_flattened(self):
        g = american_football_api.normalize_game(NFL_GAME)
        assert g["fixture"]["id"] == 13146
        assert g["fixture"]["date"].startswith("2024-09-06T00:20")
        assert g["fixture"]["status"] == "FT"
        assert g["goals"] == {"home": 21, "away": 17}
        assert g["teams"]["home"]["winner"] is True
        assert g["sport"] == "american-football"

    async def test_preseason_games_are_dropped(self, monkeypatch):
        preseason = {**NFL_GAME, "game": {**NFL_GAME["game"], "id": 1, "stage": "Pre Season"}}

        async def fake_get(sport, path, params):
            return {"response": [preseason, NFL_GAME]}
        monkeypatch.setattr("services.api_sports.api_sports_get", fake_get)
        games = await american_football_api.get_season_games(1, 2024)
        assert [g["fixture"]["id"] for g in games] == [13146]

    def test_two_way_market(self):
        upcoming = american_football_api.normalize_game({
            **NFL_GAME, "game": {**NFL_GAME["game"], "id": 2, "status": {"short": "NS"}},
            "scores": {"home": {"total": None}, "away": {"total": None}},
        })
        pred = american_football_api.predict(upcoming, build_team_records([], american_football_api.RATING))
        assert pred["draw_prob"] == 0 and pred["model_used"] == "rule_based_american-football"

    def test_season_switches_after_super_bowl(self):
        comp = american_football_api.COMPETITIONS[1]
        assert resolve_season(comp, datetime(2027, 2, 10, tzinfo=timezone.utc)) == 2026
        assert resolve_season(comp, datetime(2026, 11, 9, tzinfo=timezone.utc)) == 2026


class TestVolleyball:
    def test_sets_score_and_winner(self):
        g = volleyball_api.normalize_game(VOLLEY_GAME)
        assert g["goals"] == {"home": 3, "away": 2}
        assert g["teams"]["home"]["winner"] is True

    def test_never_predicts_a_draw(self):
        records = build_team_records([volleyball_api.normalize_game(VOLLEY_GAME)], volleyball_api.RATING)
        upcoming = volleyball_api.normalize_game({**VOLLEY_GAME, "id": 9, "status": {"short": "NS"},
                                                  "scores": {"home": None, "away": None}})
        assert volleyball_api.predict(upcoming, records)["draw_prob"] == 0


class TestHandball:
    def test_draw_is_recorded(self):
        g = handball_api.normalize_game(HANDBALL_DRAW)
        assert g["teams"]["home"]["winner"] is False and g["teams"]["away"]["winner"] is False

    def test_three_way_market(self):
        records = build_team_records([handball_api.normalize_game(HANDBALL_DRAW)], handball_api.RATING)
        assert records[250].draws == 1
        upcoming = handball_api.normalize_game({**HANDBALL_DRAW, "id": 9, "status": {"short": "NS"},
                                                "scores": {"home": None, "away": None}})
        pred = handball_api.predict(upcoming, records)
        assert 0 < pred["draw_prob"] <= 10
        assert pred["home_prob"] + pred["draw_prob"] + pred["away_prob"] == pytest.approx(100, abs=0.2)


class TestAvailability:
    @pytest.mark.parametrize("enabled", [True, False])
    def test_public_sports_follows_switch(self, monkeypatch, enabled):
        monkeypatch.setattr(aggregator, "ENABLED", enabled)
        import main
        body = TestClient(main.app).get("/api/public/sports").json()
        assert body["football"] is True
        assert {k for k in body if k != "football"} == set(aggregator.SPORT_SERVICES)
        assert all(v is enabled for k, v in body.items() if k != "football")
        assert "tennis" not in body

    def test_every_sport_has_leagues_and_is_callable(self):
        from services.api_sports import ACTIVE_SPORTS
        for sport, svc in aggregator.SPORT_SERVICES.items():
            assert sport in ACTIVE_SPORTS
            assert svc.COMPETITIONS and all(c.id is not None for c in svc.COMPETITIONS.values())
