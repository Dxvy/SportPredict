"""
Read-only aggregates for the admin panel, computed from Supabase with the
service-role client (RLS bypassed, so every user's rows are visible).

The app is small, so rows are pulled page by page and aggregated in Python
instead of adding SQL views/RPCs (no migration needed). ``_MAX_ROWS`` caps a
single scan so a runaway table can never stall the backend.

All functions here are blocking (supabase-py is sync): call them through
``run_in_threadpool`` from async code.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

logger = logging.getLogger(__name__)

_PAGE_SIZE = 1000          # PostgREST's default max rows per request
_MAX_ROWS = 50_000
_USERS_PAGE_SIZE = 200
_MAX_USER_PAGES = 50

# Confidence buckets (percent) for the calibration table: lower bound inclusive.
CONFIDENCE_BUCKETS: list[tuple[int, int]] = [(0, 50), (50, 60), (60, 70), (70, 101)]


def _parse_ts(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _iso(value: Any) -> str | None:
    parsed = _parse_ts(value)
    return parsed.isoformat() if parsed else None


def fetch_all_rows(client, table: str, columns: str) -> list[dict]:
    """Read every row of ``table`` (up to _MAX_ROWS), one page at a time."""
    rows: list[dict] = []
    start = 0
    while start < _MAX_ROWS:
        res = client.table(table).select(columns).range(start, start + _PAGE_SIZE - 1).execute()
        page = res.data or []
        rows.extend(page)
        if len(page) < _PAGE_SIZE:
            break
        start += _PAGE_SIZE
    else:
        logger.warning("admin_stats: %s scan stopped at %d rows", table, _MAX_ROWS)
    return rows


def fetch_all_users(client) -> list[dict]:
    """List Supabase auth users as plain dicts (email, provider, timestamps)."""
    users: list[dict] = []
    for page in range(1, _MAX_USER_PAGES + 1):
        batch = client.auth.admin.list_users(page=page, per_page=_USERS_PAGE_SIZE) or []
        for user in batch:
            app_meta = getattr(user, "app_metadata", None) or {}
            users.append({
                "id": str(getattr(user, "id", "")),
                "email": getattr(user, "email", None),
                "provider": app_meta.get("provider"),
                "created_at": _iso(getattr(user, "created_at", None)),
                "last_sign_in_at": _iso(getattr(user, "last_sign_in_at", None)),
                "is_anonymous": bool(getattr(user, "is_anonymous", False)),
            })
        if len(batch) < _USERS_PAGE_SIZE:
            break
    return users


def _accuracy(correct: int, resolved: int) -> float | None:
    return round(correct / resolved * 100, 1) if resolved else None


def prediction_summary(rows: list[dict], now: datetime | None = None) -> dict[str, Any]:
    """Totals, accuracy and per-confidence calibration for prediction_history rows."""
    now = now or datetime.now(timezone.utc)
    week_ago = now - timedelta(days=7)

    total = len(rows)
    pending = sum(1 for r in rows if r.get("result") is None)
    resolved_rows = [r for r in rows if r.get("result") is not None]
    correct = sum(1 for r in resolved_rows if r.get("correct") is True)
    last_7d = sum(1 for r in rows if (ts := _parse_ts(r.get("created_at"))) and ts >= week_ago)

    buckets = []
    for low, high in CONFIDENCE_BUCKETS:
        in_bucket = [r for r in resolved_rows if low <= int(r.get("confidence") or 0) < high]
        ok = sum(1 for r in in_bucket if r.get("correct") is True)
        buckets.append({
            "label": f"{low}%+" if high > 100 else f"{low}-{high}%",
            "resolved": len(in_bucket),
            "correct": ok,
            "accuracy": _accuracy(ok, len(in_bucket)),
        })

    return {
        "total": total,
        "pending": pending,
        "resolved": len(resolved_rows),
        "correct": correct,
        "accuracy": _accuracy(correct, len(resolved_rows)),
        "last_7d": last_7d,
        "by_confidence": buckets,
    }


def user_summary(users: list[dict], now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    week_ago = now - timedelta(days=7)
    real = [u for u in users if not u.get("is_anonymous")]
    providers: dict[str, int] = defaultdict(int)
    for u in real:
        providers[u.get("provider") or "unknown"] += 1
    return {
        "total": len(real),
        "new_last_7d": sum(1 for u in real if (ts := _parse_ts(u.get("created_at"))) and ts >= week_ago),
        "active_last_7d": sum(1 for u in real if (ts := _parse_ts(u.get("last_sign_in_at"))) and ts >= week_ago),
        "by_provider": dict(sorted(providers.items())),
    }


def users_with_activity(users: list[dict], predictions: list[dict], grids: list[dict]) -> list[dict]:
    """Join each user with their prediction/grid counts, newest sign-up first."""
    per_user: dict[str, dict[str, int]] = defaultdict(lambda: {"predictions": 0, "resolved": 0, "correct": 0, "grids": 0})
    for row in predictions:
        stats = per_user[str(row.get("user_id"))]
        stats["predictions"] += 1
        if row.get("result") is not None:
            stats["resolved"] += 1
            if row.get("correct") is True:
                stats["correct"] += 1
    for row in grids:
        per_user[str(row.get("user_id"))]["grids"] += 1

    result = []
    for user in users:
        if user.get("is_anonymous"):
            continue
        stats = per_user.get(user["id"], {"predictions": 0, "resolved": 0, "correct": 0, "grids": 0})
        result.append({
            **{k: user.get(k) for k in ("id", "email", "provider", "created_at", "last_sign_in_at")},
            **stats,
            "accuracy": _accuracy(stats["correct"], stats["resolved"]),
        })
    result.sort(key=lambda u: u.get("created_at") or "", reverse=True)
    return result


def collect_stats(client) -> dict[str, Any]:
    """Everything the panel's "Statistiques" and "Utilisateurs" sections show."""
    users = fetch_all_users(client)
    predictions = fetch_all_rows(client, "prediction_history", "user_id,result,correct,confidence,created_at")
    grids = fetch_all_rows(client, "lottery_grids", "user_id")
    push_subs = fetch_all_rows(client, "push_subscriptions", "user_id")
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "users": user_summary(users),
        "predictions": prediction_summary(predictions),
        "lottery_grids": {"total": len(grids)},
        "push_subscriptions": {"total": len(push_subs), "users": len({r.get("user_id") for r in push_subs})},
        "user_list": users_with_activity(users, predictions, grids),
    }
