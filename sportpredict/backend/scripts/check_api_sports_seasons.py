"""
Check that api-sports serves the current season for every configured league.

Usage (from sportpredict/backend, with API_SPORTS_API_KEY in .env):

    python -m scripts.check_api_sports_seasons

Cost: one free /status call per sport, then ONE /games request per league
(8 today) counted against each sport's 100/day quota. Prints only plan,
quota and per-league game counts — never the key or account details.
"""

from __future__ import annotations

import asyncio
from collections import Counter

from services.api_sports import APISportsError, api_sports_get, quota_status
from services.multisport_aggregator import SPORT_SERVICES, league_ids
from services.multisport_common import is_finished, is_upcoming


async def main() -> int:
    failures = 0
    for sport, svc in SPORT_SERVICES.items():
        try:
            status = (await api_sports_get(sport, "/status")).get("response") or {}
            plan = (status.get("subscription") or {}).get("plan")
            requests = status.get("requests") or {}
            print(f"\n[{sport}] plan={plan} requests today={requests.get('current')}/{requests.get('limit_day')}")
        except APISportsError as exc:
            print(f"\n[{sport}] /status failed: {exc}")

        for lid in league_ids(sport):
            comp = svc.COMPETITIONS[lid]
            season = svc.resolve_season(lid)
            try:
                games = await svc.get_season_games(lid)
            except APISportsError as exc:
                failures += 1
                print(f"  KO  {comp.name:<22} season={season!s:<10} {exc}")
                continue
            statuses = Counter(g["fixture"]["status"] for g in games)
            dates = sorted(g["fixture"]["date"] for g in games if g["fixture"]["date"])
            span = f"{dates[0][:10]} -> {dates[-1][:10]}" if dates else "-"
            print(
                f"  OK  {comp.name:<22} season={season!s:<10} games={len(games):<5} "
                f"finished={sum(is_finished(g) for g in games):<5} upcoming={sum(is_upcoming(g) for g in games):<5} "
                f"span={span} statuses={dict(statuses.most_common(4))}"
            )
            if not games:
                failures += 1

    print("\nquota:", quota_status())
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
