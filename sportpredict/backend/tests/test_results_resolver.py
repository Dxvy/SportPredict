"""Tests for prediction resolution by fixture id (no network, no real Supabase)."""

from __future__ import annotations

import httpx
import pytest

import services.football_api as football_api
import services.results_resolver as resolver
from services.football_api import APIFootballError, get_match_outcome, outcome_from_match


def _match(status="FINISHED", full=None, regular=None, duration="REGULAR"):
    score = {"duration": duration, "fullTime": full or {"home": None, "away": None}}
    if regular is not None:
        score["regularTime"] = regular
    return {"id": 1, "status": status, "score": score}


# ---------------------------------------------------------------------------
# outcome_from_match / get_match_outcome
# ---------------------------------------------------------------------------

class TestOutcome:
    def test_home_win(self):
        assert outcome_from_match(_match(full={"home": 2, "away": 0})) == "HOME"

    def test_away_win(self):
        assert outcome_from_match(_match(full={"home": 0, "away": 1})) == "AWAY"

    def test_draw(self):
        assert outcome_from_match(_match(full={"home": 1, "away": 1})) == "DRAW"

    def test_not_finished(self):
        assert outcome_from_match(_match(status="IN_PLAY", full={"home": 1, "away": 0})) is None

    def test_extra_time_is_a_draw_at_90_minutes(self):
        m = _match(full={"home": 2, "away": 1}, regular={"home": 1, "away": 1}, duration="EXTRA_TIME")
        assert outcome_from_match(m) == "DRAW"

    def test_penalties_use_regular_time(self):
        # Shape from the v4 docs sample, with the legacy homeTeam/awayTeam keys
        m = _match(
            full={"homeTeam": 7, "awayTeam": 6},
            regular={"homeTeam": 1, "awayTeam": 1},
            duration="PENALTY_SHOOTOUT",
        )
        assert outcome_from_match(m) == "DRAW"

    def test_second_leg_with_extra_time_but_winner_at_90(self):
        # e.g. aggregate tied after a 2-0 win in 90 minutes, then extra time
        m = _match(full={"home": 3, "away": 1}, regular={"home": 2, "away": 0}, duration="EXTRA_TIME")
        assert outcome_from_match(m) == "HOME"

    def test_incomplete_score(self):
        assert outcome_from_match(_match(full={"home": None, "away": None})) is None

    async def test_get_match_outcome_calls_match_endpoint(self, monkeypatch):
        calls = []

        async def fake_get(path, params=None):
            calls.append(path)
            return _match(full={"home": 0, "away": 3})

        monkeypatch.setattr(football_api, "_get", fake_get)
        assert await get_match_outcome(42) == "AWAY"
        assert calls == ["/matches/42"]


# ---------------------------------------------------------------------------
# resolve_pending_predictions
# ---------------------------------------------------------------------------

class _Result:
    def __init__(self, data, count=None):
        self.data = data
        self.count = count


class _Query:
    """Minimal chainable stand-in for the supabase-py query builder."""

    def __init__(self, db, table):
        self.db, self.table, self.filters, self.payload = db, table, [], None
        self.count_mode = None

    def select(self, *_a, count=None):
        self.count_mode = count
        return self

    @property
    def not_(self):
        self.filters.append("not")
        return self

    def is_(self, col, val):
        self.filters.append(("is", col, val))
        return self

    def lt(self, col, val):
        self.filters.append(("lt", col, val))
        return self

    def eq(self, col, val):
        self.filters.append(("eq", col, val))
        return self

    def update(self, payload):
        self.payload = payload
        return self

    def execute(self):
        if self.table == "push_subscriptions":
            if self.db.push_fails:
                raise RuntimeError("push table down")
            return _Result([])
        if self.payload is not None:
            row_id = next(f[2] for f in self.filters if f[0] == "eq")
            self.db.updates[row_id] = self.payload
            return _Result([])
        if self.count_mode:
            return _Result([], count=self.db.missing_count)
        return _Result(self.db.pending)


class _FakeDB:
    def __init__(self, pending, missing_count=0, push_fails=False):
        self.pending = pending
        self.missing_count = missing_count
        self.push_fails = push_fails
        self.updates: dict[str, dict] = {}

    def table(self, name):
        return _Query(self, name)


def _row(row_id, fixture_id, prediction, user="u1"):
    return {
        "id": row_id, "fixture_id": fixture_id, "prediction": prediction, "user_id": user,
        "homeTeam": "A", "awayTeam": "B", "kickoff_at": "2026-11-29T20:00:00+00:00",
    }


@pytest.fixture
def no_sleep(monkeypatch):
    async def _instant(_seconds):
        return None
    monkeypatch.setattr(resolver.asyncio, "sleep", _instant)


async def test_same_fixture_is_fetched_once(monkeypatch, no_sleep):
    db = _FakeDB([_row("r1", 10, "HOME", "u1"), _row("r2", 10, "AWAY", "u2")])
    monkeypatch.setattr(resolver, "get_admin_client", lambda: db)
    calls = []

    async def fake_outcome(fixture_id):
        calls.append(fixture_id)
        return "HOME"

    monkeypatch.setattr(resolver, "get_match_outcome", fake_outcome)

    assert await resolver.resolve_pending_predictions() == 2
    assert calls == [10]
    assert db.updates == {
        "r1": {"result": "HOME", "correct": True},
        "r2": {"result": "HOME", "correct": False},
    }


async def test_network_error_does_not_stop_the_loop(monkeypatch, no_sleep):
    db = _FakeDB([_row("r1", 10, "HOME"), _row("r2", 11, "DRAW"), _row("r3", 12, "AWAY")])
    monkeypatch.setattr(resolver, "get_admin_client", lambda: db)

    async def fake_outcome(fixture_id):
        if fixture_id == 10:
            raise httpx.ConnectTimeout("timeout")
        if fixture_id == 11:
            raise APIFootballError(500, "boom")
        return "AWAY"

    monkeypatch.setattr(resolver, "get_match_outcome", fake_outcome)

    assert await resolver.resolve_pending_predictions() == 1
    assert db.updates == {"r3": {"result": "AWAY", "correct": True}}


async def test_unfinished_match_is_left_pending(monkeypatch, no_sleep):
    db = _FakeDB([_row("r1", 10, "HOME")])
    monkeypatch.setattr(resolver, "get_admin_client", lambda: db)

    async def fake_outcome(_fixture_id):
        return None

    monkeypatch.setattr(resolver, "get_match_outcome", fake_outcome)

    assert await resolver.resolve_pending_predictions() == 0
    assert db.updates == {}


async def test_notification_failure_does_not_stop_the_loop(monkeypatch, no_sleep):
    db = _FakeDB([_row("r1", 10, "HOME"), _row("r2", 11, "HOME")], push_fails=True)
    monkeypatch.setattr(resolver, "get_admin_client", lambda: db)

    async def fake_outcome(_fixture_id):
        return "HOME"

    monkeypatch.setattr(resolver, "get_match_outcome", fake_outcome)

    assert await resolver.resolve_pending_predictions() == 2


async def test_query_filters_on_fixture_id_and_kickoff(monkeypatch, no_sleep):
    db = _FakeDB([])
    seen = []
    original = db.table

    def spy(name):
        q = original(name)
        seen.append(q)
        return q

    db.table = spy
    monkeypatch.setattr(resolver, "get_admin_client", lambda: db)
    await resolver.resolve_pending_predictions()

    filters = seen[0].filters
    assert ("is", "result", "null") in filters
    assert "not" in filters and ("is", "fixture_id", "null") in filters
    assert any(f[0] == "lt" and f[1] == "kickoff_at" for f in filters if isinstance(f, tuple))
