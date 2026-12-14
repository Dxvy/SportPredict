"""
Resolves pending predictions in ``prediction_history`` against finished
matches, then notifies users of the outcome via Web Push.

Each prediction is resolved by its football-data.org match id (``fixture_id``)
and its ISO kickoff time (``kickoff_at``), both saved by the frontend since the
20261130120000 migration. The display-only ``matchDate`` text column and the
league name are no longer used: the former has no year and cannot be compared
to a timestamp, the latter did not always match football-data.org's naming.

Runs periodically via the AsyncIOScheduler set up in main.py, and can also be
triggered manually via POST /api/notifications/resolve-predictions.
"""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import httpx

from services.football_api import APIFootballError, get_match_outcome
from services.push import send_push_notification
from services.supabase_admin import get_admin_client

logger = logging.getLogger(__name__)

# football-data.org free tier allows 10 requests/minute.
_REQUEST_DELAY_SECONDS = 6

# A match is only looked up once it should be over (90 min + half time + margin).
_RESOLVE_AFTER = timedelta(hours=2)


async def resolve_pending_predictions() -> int:
    """
    Find predictions whose match should be over but have no result yet,
    look up the actual outcome once per match, fill in result/correct on every
    matching row, and push a notification to each owning user.
    Returns the number of prediction rows resolved.
    """
    client = get_admin_client()
    if client is None:
        logger.warning("Supabase admin client not configured — skipping resolution")
        return 0

    cutoff_iso = (datetime.now(timezone.utc) - _RESOLVE_AFTER).isoformat()
    pending = (
        client.table("prediction_history")
        .select("*")
        .is_("result", "null")
        .not_.is_("fixture_id", "null")
        .lt("kickoff_at", cutoff_iso)
        .execute()
    )

    # Group rows by match so each fixture costs a single API call
    rows_by_fixture: dict[int, list[dict]] = defaultdict(list)
    for row in pending.data or []:
        rows_by_fixture[int(row["fixture_id"])].append(row)

    resolved = 0
    not_finished = 0
    failures = 0

    for fixture_id, rows in rows_by_fixture.items():
        try:
            outcome = await get_match_outcome(fixture_id)
        except (APIFootballError, httpx.HTTPError) as exc:
            logger.warning("Result lookup failed for fixture %s: %s", fixture_id, exc)
            failures += 1
            await asyncio.sleep(_REQUEST_DELAY_SECONDS)
            continue

        if outcome is None:
            not_finished += 1
            await asyncio.sleep(_REQUEST_DELAY_SECONDS)
            continue

        for row in rows:
            correct = outcome == row["prediction"]
            try:
                client.table("prediction_history").update(
                    {"result": outcome, "correct": correct}
                ).eq("id", row["id"]).execute()
            except Exception as exc:  # noqa: BLE001 — one bad row must not stop the run
                logger.warning("Could not save result for prediction %s: %s", row["id"], exc)
                failures += 1
                continue
            resolved += 1

            try:
                _notify_user(client, row, outcome, correct)
            except Exception as exc:  # noqa: BLE001 — notifications are best effort
                logger.warning("Notification failed for prediction %s: %s", row["id"], exc)

        await asyncio.sleep(_REQUEST_DELAY_SECONDS)

    missing_ids = _count_pending_without_fixture(client)
    logger.info(
        "Prediction resolution: %d resolved, %d matches not finished yet, "
        "%d failures, %s pending rows without fixture_id",
        resolved, not_finished, failures,
        missing_ids if missing_ids is not None else "unknown",
    )
    return resolved


def _count_pending_without_fixture(client) -> int | None:
    """Count legacy rows that can never be resolved automatically."""
    try:
        res = (
            client.table("prediction_history")
            .select("id", count="exact")
            .is_("result", "null")
            .is_("fixture_id", "null")
            .execute()
        )
    except Exception as exc:  # noqa: BLE001 — diagnostics only
        logger.warning("Could not count pending rows without fixture_id: %s", exc)
        return None
    return res.count if res.count is not None else len(res.data or [])


def _notify_user(client, row: dict, outcome: str, correct: bool) -> None:
    """Push a result notification to every device the user subscribed from."""
    subs = (
        client.table("push_subscriptions")
        .select("*")
        .eq("user_id", row["user_id"])
        .execute()
    )

    title = "Prediction resolved"
    verdict = "You called it!" if correct else "Missed this one."
    body = f"{row['homeTeam']} vs {row['awayTeam']} — {verdict} (Result: {outcome})"

    for sub in subs.data:
        subscription_info = {
            "endpoint": sub["endpoint"],
            "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]},
        }
        send_push_notification(subscription_info, title, body, url="/dashboard")
