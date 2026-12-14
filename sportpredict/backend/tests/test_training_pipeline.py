"""Offline tests for the training-data builder and the chronological split."""

from __future__ import annotations

import numpy as np
import pandas as pd

import ml.build_training_data as btd
from ml.features import FEATURE_COLS
from ml.train import split_data


def _csv_row(date, home, away, hg, ag):
    ftr = "H" if hg > ag else "A" if ag > hg else "D"
    return {"Date": date, "HomeTeam": home, "AwayTeam": away,
            "FTHG": str(hg), "FTAG": str(ag), "FTR": ftr}


def test_h2h_never_uses_future_matches(monkeypatch):
    # "X" and "Y" meet in league E1 in August, and again in E0 in May.
    data = {
        ("E0", "2526"): [_csv_row("10/05/2026", "X", "Y", 3, 0)],
        ("E1", "2526"): [_csv_row("10/08/2025", "X", "Y", 0, 0)],
    }
    monkeypatch.setattr(btd, "SEASONS", ["2526"])
    monkeypatch.setattr(btd, "LEAGUES", {"E0": "PL", "E1": "Champ"})
    monkeypatch.setattr(btd, "_download_csv", lambda lg, s: data.get((lg, s)))
    monkeypatch.setattr(btd.time, "sleep", lambda _s: None)

    rows = btd.build_rows()
    assert [r["date"] for r in rows] == ["2025-08-10", "2026-05-10"]
    # First meeting has no prior H2H, even though the E0 CSV is read first
    assert rows[0]["h2h_goals_avg"] == 2.5
    assert rows[1]["h2h_goals_avg"] == 0.0
    # Team stats are per league: X has no home games yet in E0
    assert rows[1]["home_goals_avg"] == 0.0
    assert list(rows[0].keys()) == FEATURE_COLS + ["result", "date", "season"]


def _frame(seasons):
    rng = np.random.default_rng(0)
    n = len(seasons)
    df = pd.DataFrame(rng.random((n, len(FEATURE_COLS))), columns=FEATURE_COLS)
    df["result"] = rng.integers(0, 3, n)
    df["season"] = seasons
    df["date"] = pd.date_range("2020-08-01", periods=n, freq="D").strftime("%Y-%m-%d")
    return df


def test_chronological_split():
    df = _frame([2021] * 5 + [2425] * 5 + [2526] * 5)
    train, test, chrono = split_data(df, 0.15, "2526")
    assert chrono
    assert set(test["season"]) == {"2526"}
    assert train["date"].max() < test["date"].min()


def test_random_split_without_metadata():
    df = _frame([2021] * 20).drop(columns=["date", "season"])
    _train, _test, chrono = split_data(df, 0.25, "2526")
    assert not chrono
