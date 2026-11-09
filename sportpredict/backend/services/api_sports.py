"""
Shared async client for every api-sports.io product used by the multisport
features (basketball, baseball, hockey, rugby, american football, volleyball,
handball).

Docs: https://api-sports.io/documentation

Quota model
-----------
Each api-sports product is a separate subscription, so the free plan gives
100 requests/day *per sport* (and ~10 requests/minute per sport). This module
enforces both on our side:

- A per-sport sliding-window limiter keeps us under the per-minute cap.
- A per-sport daily counter (reset at 00:00 UTC, synced from the
  ``x-ratelimit-requests-remaining`` / ``x-ratelimit-requests-limit``
  response headers whenever they're present) stops outgoing calls once
  ``API_SPORTS_DAILY_BUDGET`` (default 90) requests have been spent that day.
  Callers get ``APISportsBudgetExceeded`` and are expected to serve their
  stale cache instead (see services/multisport_aggregator.py).

``/status`` calls are free on api-sports' side, so they're neither blocked by
nor counted against the budget.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import date, datetime, timezone
from typing import Any

import httpx
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

# One key for all api-sports.io products (set in .env / Railway).
_API_KEY = os.getenv("API_SPORTS_API_KEY", "")

# Public, stable hosts — constants, not secrets, so they live in code.
API_SPORTS_HOSTS: dict[str, str] = {
    "basketball": "https://v1.basketball.api-sports.io",
    "hockey":     "https://v1.hockey.api-sports.io",
    "rugby":      "https://v1.rugby.api-sports.io",
    "baseball":   "https://v1.baseball.api-sports.io",
    "american-football": "https://v1.american-football.api-sports.io",
    "volleyball": "https://v1.volleyball.api-sports.io",
    "handball":   "https://v1.handball.api-sports.io",
    # Inert: kept for reference only, never called (see ACTIVE_SPORTS).
    # The NBA product duplicates basketball's NBA league (id 12), which is
    # what the app uses.
    "afl":        "https://v1.afl.api-sports.io",
    "formula-1":  "https://v1.formula-1.api-sports.io",
    "mma":        "https://v1.mma.api-sports.io",
    "nba":        "https://v2.nba.api-sports.io",
}

# The only sports this app is allowed to call. Anything else in
# API_SPORTS_HOSTS is rejected by api_sports_get() before any network I/O.
ACTIVE_SPORTS: frozenset[str] = frozenset({
    "basketball", "baseball", "hockey", "rugby", "american-football", "volleyball", "handball",
})

_TIMEOUT = httpx.Timeout(10.0, connect=5.0)

# Daily safety margin below the free plan's 100 requests/day per sport.
DAILY_BUDGET = int(os.getenv("API_SPORTS_DAILY_BUDGET", "90"))

# api-sports' free plan allows ~10 requests/minute per sport; stay just under.
_MAX_REQUESTS_PER_MINUTE = 9
_MAX_RETRIES = 2
_DEFAULT_RETRY_AFTER_SECONDS = 10.0

# Paths that api-sports does not count against the daily quota.
_FREE_PATHS = frozenset({"/status"})


class APISportsError(Exception):
    """Raised when api-sports returns an unexpected status or an error payload."""

    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        super().__init__(f"api-sports error {status_code}: {detail}")


class APISportsBudgetExceeded(APISportsError):
    """Raised instead of calling the API once a sport's daily budget is spent."""

    def __init__(self, sport: str, used: int, budget: int):
        self.sport = sport
        super().__init__(429, f"daily budget reached for {sport} ({used}/{budget})")


# ---------------------------------------------------------------------------
# Per-minute limiter (one instance per sport)
# ---------------------------------------------------------------------------

class _RateLimiter:
    """Async sliding-window limiter shared by every call for one sport."""

    def __init__(self, max_per_minute: int) -> None:
        self._max = max_per_minute
        self._lock = asyncio.Lock()
        self._timestamps: list[float] = []

    async def acquire(self) -> None:
        async with self._lock:
            while True:
                now = time.monotonic()
                self._timestamps = [t for t in self._timestamps if now - t < 60]
                if len(self._timestamps) < self._max:
                    self._timestamps.append(now)
                    return
                wait = 60 - (now - self._timestamps[0])
                logger.info("api-sports limiter: at %d req/min cap, waiting %.1fs", self._max, wait)
                await asyncio.sleep(max(wait, 0.1))


_limiters: dict[str, _RateLimiter] = {}


def _limiter_for(sport: str) -> _RateLimiter:
    if sport not in _limiters:
        _limiters[sport] = _RateLimiter(_MAX_REQUESTS_PER_MINUTE)
    return _limiters[sport]


# ---------------------------------------------------------------------------
# Daily quota tracking (in-process, reset at 00:00 UTC)
# ---------------------------------------------------------------------------

_quota: dict[str, dict[str, Any]] = {}


def _today_utc() -> date:
    return datetime.now(timezone.utc).date()


def _quota_entry(sport: str) -> dict[str, Any]:
    """Return the sport's counter for today, resetting it if the UTC day changed."""
    today = _today_utc()
    entry = _quota.get(sport)
    if entry is None or entry["day"] != today:
        entry = {"day": today, "used": 0, "remaining": None, "limit": None}
        _quota[sport] = entry
    return entry


def _record_call(sport: str, headers: httpx.Headers | dict) -> None:
    """
    Count one request against the sport's daily budget. When api-sports sent
    its daily quota headers, trust them over our local count — they also
    reflect calls made before a restart or from other environments sharing
    the same key.
    """
    entry = _quota_entry(sport)
    remaining = _int_header(headers, "x-ratelimit-requests-remaining")
    limit = _int_header(headers, "x-ratelimit-requests-limit")

    if remaining is not None:
        entry["remaining"] = remaining
    if limit is not None:
        entry["limit"] = limit

    if remaining is not None and limit is not None:
        entry["used"] = max(limit - remaining, 0)
    else:
        entry["used"] += 1


def _int_header(headers: httpx.Headers | dict, name: str) -> int | None:
    value = headers.get(name)
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def is_budget_exhausted(sport: str) -> bool:
    """True once the sport has spent DAILY_BUDGET requests (or upstream says 0 left)."""
    entry = _quota_entry(sport)
    if entry["remaining"] is not None and entry["remaining"] <= 0:
        return True
    return entry["used"] >= DAILY_BUDGET


def quota_status() -> dict[str, dict[str, Any]]:
    """Snapshot of today's usage per active sport, for health/debug endpoints."""
    return {
        sport: {
            "used": _quota_entry(sport)["used"],
            "remaining_upstream": _quota_entry(sport)["remaining"],
            "budget": DAILY_BUDGET,
        }
        for sport in sorted(ACTIVE_SPORTS)
    }


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

def _make_client() -> httpx.AsyncClient:
    """Factory kept separate so tests can swap in an httpx.MockTransport."""
    # x-apisports-key is the only header api-sports accepts; extra headers
    # make it reject the request.
    return httpx.AsyncClient(headers={"x-apisports-key": _API_KEY}, timeout=_TIMEOUT)


def _retry_after_seconds(response: httpx.Response) -> float:
    value = response.headers.get("Retry-After")
    try:
        return float(value) if value is not None else _DEFAULT_RETRY_AFTER_SECONDS
    except ValueError:
        return _DEFAULT_RETRY_AFTER_SECONDS


async def api_sports_get(sport: str, path: str, params: dict[str, Any] | None = None) -> dict:
    """
    GET ``{host}{path}`` for ``sport`` and return the parsed JSON body.

    Raises ``APISportsBudgetExceeded`` without any network call when the
    sport's daily budget is spent (except for free ``/status`` calls), and
    ``APISportsError`` for HTTP errors, retries-exhausted 429s, or an
    ``errors`` payload (api-sports reports most failures as HTTP 200 with a
    non-empty ``errors`` object).
    """
    if sport not in ACTIVE_SPORTS:
        raise ValueError(f"api-sports sport {sport!r} is not enabled")

    counted = path not in _FREE_PATHS
    if counted and is_budget_exhausted(sport):
        used = _quota_entry(sport)["used"]
        logger.warning("api-sports %s: daily budget reached (%d/%d) — serving cache instead of calling %s",
                       sport, used, DAILY_BUDGET, path)
        raise APISportsBudgetExceeded(sport, used, DAILY_BUDGET)

    url = f"{API_SPORTS_HOSTS[sport]}{path}"

    for attempt in range(_MAX_RETRIES + 1):
        await _limiter_for(sport).acquire()

        async with _make_client() as client:
            response = await client.get(url, params=params or {})

        if counted:
            _record_call(sport, response.headers)

        rate_limited = response.status_code == 429
        body: dict = {}
        if not rate_limited:
            if response.status_code != 200:
                raise APISportsError(response.status_code, response.text[:200])
            body = response.json()
            errors = body.get("errors")
            if errors and isinstance(errors, dict):
                if "rateLimit" in errors:
                    rate_limited = True
                elif "requests" in errors:
                    # Upstream daily quota is gone — make our guard reflect it.
                    _quota_entry(sport)["remaining"] = 0
                    raise APISportsError(429, str(errors["requests"]))
                else:
                    raise APISportsError(400, str(errors)[:200])

        if not rate_limited:
            return body

        if attempt >= _MAX_RETRIES:
            raise APISportsError(429, f"{sport} rate limit — retries exhausted")
        wait = _retry_after_seconds(response)
        logger.warning("api-sports %s: 429 on %s (attempt %d/%d) — retrying in %.0fs",
                       sport, path, attempt + 1, _MAX_RETRIES, wait)
        await asyncio.sleep(wait)

    raise APISportsError(429, f"{sport} rate limit — retries exhausted")
