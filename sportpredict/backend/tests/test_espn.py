"""Tests for the ESPN source: normalization, day-by-day season assembly with
frozen past days, standings, and how the multisport cache picks a source.
Payloads mirror real ESPN scoreboard / standings answers (trimmed)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

import services.espn_api as espn_api
import services.multisport_aggregator as aggregator

TODAY = date(2026, 12, 14)


def _event(event_id, day, home, away, home_score="0", away_score="0", state="post",
           completed=True, name=None, home_winner=None, season_type=2):
    status_name = name or {"pre": "STATUS_SCHEDULED", "in": "STATUS_IN_PROGRESS", "post": "STATUS_FINAL"}[state]
    home_c = {"id": str(home), "homeAway": "home", "score": home_score,
              "team": {"id": str(home), "displayName": f"Team {home}"}}
    away_c = {"id": str(away), "homeAway": "away", "score": away_score,
              "team": {"id": str(away), "displayName": f"Team {away}"}}
    if home_winner is not None:
        home_c["winner"], away_c["winner"] = home_winner, not home_winner
    return {
        "id": str(event_id),
        "date": f"{day.isoformat()}T00:00Z",
        "season": {"year": 2027, "type": season_type, "slug": "regular-season"},
        "status": {"type": {"name": status_name, "state": state, "completed": completed,
                            "description": status_name.title()}},
        "competitions": [{"competitors": [home_c, away_c]}],
    }


def _normalize(event, sport="hockey", league_id=57):
    return espn_api.normalize_event(event, sport, league_id, "NHL")


class TestNormalize:
    def test_final_uses_espn_winner_flag(self):
        # Shootout: ESPN may report a tied score but flags the winner.
        g = _normalize(_event(1, TODAY, 5, 7, "3", "3", home_winner=False))
        assert g["teams"]["home"]["winner"] is False
        assert g["teams"]["away"]["winner"] is True
        assert g["goals"] == {"home": 3, "away": 3}
        assert g["fixture"] == {"id": 1, "date": "2026-12-14T00:00Z", "status": "FT", "status_long": "Status_Final"}
        assert g["league"] == {"id": 57, "name": "NHL", "season": 2027}
        assert g["teams"]["home"]["id"] == 5 and g["teams"]["home"]["name"] == "Team 5"
        assert set(g) == {"fixture", "teams", "goals", "league", "sport"}

    def test_final_without_flag_falls_back_to_scores(self):
        g = _normalize(_event(1, TODAY, 5, 7, "101", "99"), "basketball", 12)
        assert g["teams"]["home"]["winner"] is True and g["teams"]["away"]["winner"] is False

    def test_tie_is_a_draw(self):
        g = _normalize(_event(1, TODAY, 5, 7, "20", "20"), "american-football", 1)
        assert g["teams"]["home"]["winner"] is False and g["teams"]["away"]["winner"] is False

    def test_scheduled_game_has_no_score_or_winner(self):
        g = _normalize(_event(1, TODAY, 5, 7, state="pre", completed=False))
        assert g["fixture"]["status"] == "NS"
        assert g["goals"] == {"home": None, "away": None}
        assert g["teams"]["home"]["winner"] is None

    def test_postponed(self):
        g = _normalize(_event(1, TODAY, 5, 7, state="post", completed=False, name="STATUS_POSTPONED"))
        assert g["fixture"]["status"] == "PST"
        assert g["teams"]["home"]["winner"] is None

    def test_missing_side_is_dropped(self):
        ev = _event(1, TODAY, 5, 7)
        ev["competitions"][0]["competitors"].pop()
        assert _normalize(ev) is None


class TestSeasonWindow:
    def test_mid_season_starts_at_season_start(self):
        days = espn_api.season_window(espn_api.LEAGUES[("hockey", 57)], TODAY)
        assert days[0] == date(2026, 10, 1)
        assert days[-1] == TODAY + timedelta(days=espn_api.UPCOMING_DAYS)

    def test_before_season_start_looks_back_to_last_season_bounded(self):
        days = espn_api.season_window(espn_api.LEAGUES[("baseball", 1)], TODAY)
        assert days[0] >= TODAY - timedelta(days=240)
        assert days[0] == max(date(2026, 3, 15), TODAY - timedelta(days=240))


@pytest.fixture
def espn_calls(monkeypatch):
    """Serve a tiny NHL season: one final game on Oct 10, one tomorrow."""
    calls: list[str] = []
    final_day = date(2026, 10, 10)
    upcoming_day = TODAY + timedelta(days=1)

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if request.url.path.endswith("/standings"):
            return httpx.Response(200, json=STANDINGS)
        day = request.url.params["dates"]
        events = []
        if day == final_day.strftime("%Y%m%d"):
            events = [_event(10, final_day, 5, 7, "4", "2"),
                      _event(11, final_day, 8, 9, "1", "0", season_type=1)]  # preseason: skipped
        elif day == upcoming_day.strftime("%Y%m%d"):
            events = [_event(20, upcoming_day, 7, 5, state="pre", completed=False)]
        return httpx.Response(200, json={"events": events})

    monkeypatch.setattr(espn_api, "_make_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    return calls


class TestSeasonFetch:
    async def test_assembles_season_and_freezes_past_days(self, espn_calls):
        games = await espn_api.get_season_games("hockey", 57, today=TODAY)
        assert [g["fixture"]["id"] for g in games] == [10, 20]
        first_pass = len(espn_calls)
        assert first_pass == len(espn_api.season_window(espn_api.LEAGUES[("hockey", 57)], TODAY))

        espn_calls.clear()
        again = await espn_api.get_season_games("hockey", 57, today=TODAY)
        assert again == games
        # Only the recheck days + today + upcoming window are read again.
        assert len(espn_calls) == espn_api._RECHECK_DAYS + 1 + espn_api.UPCOMING_DAYS

    async def test_a_failed_day_fails_the_whole_refresh(self, monkeypatch):
        def handler(request):
            return httpx.Response(400, json={"code": 400, "message": "Failed to get events endpoint."})
        monkeypatch.setattr(espn_api, "_make_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        with pytest.raises(espn_api.EspnError):
            await espn_api.get_season_games("hockey", 57, today=TODAY)


STANDINGS = {
    "name": "National Hockey League",
    "children": [
        {"name": "Eastern Conference", "standings": {"entries": [
            {"team": {"id": "1", "displayName": "Boston Bruins"},
             "stats": [{"name": "playoffSeed", "value": 2}, {"name": "gamesPlayed", "value": 30},
                       {"name": "points", "value": 40}]},
            {"team": {"id": "7", "displayName": "Carolina Hurricanes"},
             "stats": [{"name": "playoffSeed", "value": 1}, {"name": "gamesPlayed", "value": 30},
                       {"name": "points", "value": 49}]},
        ]}},
        {"name": "Western Conference", "children": [
            {"name": "Central Division", "standings": {"entries": [
                {"team": {"id": "25", "displayName": "Dallas Stars"},
                 "stats": [{"name": "wins", "value": 18}, {"name": "losses", "value": 9},
                           {"name": "otLosses", "value": 2}]},
            ]}},
        ]},
    ],
}


class TestStandings:
    async def test_nested_groups_ranked_by_seed(self, espn_calls):
        rows = await espn_api.get_standings("hockey", 57)
        assert [(r["group"], r["rank"], r["team"]["name"], r["points"]) for r in rows] == [
            ("Eastern Conference", 1, "Carolina Hurricanes", 49),
            ("Eastern Conference", 2, "Boston Bruins", 40),
            ("Central Division", 1, "Dallas Stars", None),
        ]
        assert rows[2]["played"] == 29

    def test_points_dropped_outside_hockey(self):
        rows = espn_api.normalize_standings(STANDINGS, league_points=False)
        assert all(r["points"] is None for r in rows)


class TestSourceSelection:
    def test_espn_leagues_served_without_api_sports(self, monkeypatch):
        monkeypatch.setattr(aggregator, "ENABLED", False)
        monkeypatch.setattr(aggregator, "ESPN_ENABLED", True)
        assert aggregator.league_ids("basketball") == [12]
        assert aggregator.league_ids("hockey") == [57]
        assert aggregator.league_ids("baseball") == [1]
        assert aggregator.league_ids("american-football") == [1]
        assert aggregator.league_ids("rugby") == []
        assert aggregator.source("basketball", 120) is None
        assert [c["name"] for c in aggregator.competitions()["basketball"]] == ["NBA"]

        import main
        body = TestClient(main.app).get("/api/public/sports").json()
        assert body == {
            "football": True, "basketball": True, "hockey": True, "baseball": True,
            "american-football": True, "rugby": False, "volleyball": False, "handball": False,
        }

    def test_api_sports_switch_adds_the_other_leagues(self, monkeypatch):
        monkeypatch.setattr(aggregator, "ENABLED", True)
        monkeypatch.setattr(aggregator, "ESPN_ENABLED", True)
        assert aggregator.source("basketball", 12) == "espn"
        assert aggregator.source("basketball", 120) == "api_sports"
        assert aggregator.league_ids("basketball") == [12, 120, 2]

    async def test_refresh_reads_espn_and_feeds_predictions(self, monkeypatch, espn_calls):
        monkeypatch.setattr(aggregator, "ENABLED", False)
        monkeypatch.setattr(aggregator, "ESPN_ENABLED", True)

        real = espn_api.get_season_games

        async def at_today(sport, league_id):
            return await real(sport, league_id, today=TODAY)
        monkeypatch.setattr(espn_api, "get_season_games", at_today)

        await aggregator.refresh_league_games("hockey", 57)
        entry = aggregator._games_cache[("hockey", 57)]
        assert entry["last_error"] is None and len(entry["data"]) == 2
        assert entry["records"][5].wins == 1 and entry["records"][7].losses == 1
        assert aggregator.cache_status()["hockey:57"]["source"] == "espn"

        upcoming = [g for g in entry["data"] if g["fixture"]["status"] == "NS"]
        pred = aggregator.SPORT_SERVICES["hockey"].predict(upcoming[0], entry["records"])
        assert pred["model_used"] == "rule_based_hockey"
        # Team 5 (away here) won the only game, so it rates above a blank slate.
        baseline = aggregator.SPORT_SERVICES["hockey"].predict(upcoming[0], {})
        assert pred["away_prob"] > baseline["away_prob"]
