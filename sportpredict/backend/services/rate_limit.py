"""
Per-IP rate limiting for the unauthenticated (guest) router.

A small in-process sliding window instead of a new dependency: the backend
runs as a single Railway instance, so a shared store isn't needed (switch to
Redis-backed limiting if it's ever scaled horizontally).

Client IP behind Railway's proxy
--------------------------------
Each proxy appends the address it received the connection from to
X-Forwarded-For, so only the rightmost ``TRUSTED_PROXY_HOPS`` entries were
written by infrastructure we trust; anything further left was sent by the
client and can be spoofed. The client IP is therefore the entry
``TRUSTED_PROXY_HOPS`` positions from the right (default 1: Railway's edge).
Taking the leftmost entry would let anyone dodge the limit by sending a
random X-Forwarded-For header.
"""

from __future__ import annotations

import math
import os
import time
from collections import deque

from fastapi import HTTPException, Request

GUEST_RATE_LIMIT = os.getenv("GUEST_RATE_LIMIT", "30/minute")
TRUSTED_PROXY_HOPS = int(os.getenv("TRUSTED_PROXY_HOPS", "1"))

_PERIODS = {"second": 1, "minute": 60, "hour": 3600, "day": 86400}

# Prune idle IPs once the table grows past this many entries.
_MAX_TRACKED_KEYS = 10_000


def parse_rate(rate: str) -> tuple[int, int]:
    """Parse "30/minute" -> (30, 60). Accepts second/minute/hour/day (plural ok)."""
    count, _, period = rate.strip().partition("/")
    seconds = _PERIODS.get(period.strip().lower().rstrip("s"))
    if not count.strip().isdigit() or seconds is None or int(count) < 1:
        raise ValueError(f"Invalid rate limit {rate!r}; expected e.g. '30/minute'")
    return int(count), seconds


def client_ip(request: Request, trusted_hops: int = TRUSTED_PROXY_HOPS) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    parts = [p.strip() for p in forwarded.split(",") if p.strip()]
    if parts and trusted_hops > 0:
        return parts[-trusted_hops] if len(parts) >= trusted_hops else parts[0]
    return request.client.host if request.client else "unknown"


class SlidingWindowLimiter:
    def __init__(self, max_requests: int, window_seconds: int) -> None:
        self.max_requests = max_requests
        self.window = window_seconds
        self._hits: dict[str, deque[float]] = {}

    def hit(self, key: str, now: float | None = None) -> tuple[bool, float]:
        """Record a request; return (allowed, seconds until the next slot frees up)."""
        now = time.monotonic() if now is None else now
        if len(self._hits) > _MAX_TRACKED_KEYS:
            self._prune(now)
        hits = self._hits.setdefault(key, deque())
        while hits and now - hits[0] >= self.window:
            hits.popleft()
        if len(hits) >= self.max_requests:
            return False, self.window - (now - hits[0])
        hits.append(now)
        return True, 0.0

    def _prune(self, now: float) -> None:
        for key in [k for k, h in self._hits.items() if not h or now - h[-1] >= self.window]:
            del self._hits[key]


_guest_limiter = SlidingWindowLimiter(*parse_rate(GUEST_RATE_LIMIT))


async def guest_rate_limit(request: Request) -> None:
    """FastAPI dependency: 429 once an IP exceeds GUEST_RATE_LIMIT."""
    allowed, retry_after = _guest_limiter.hit(client_ip(request))
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many requests — please slow down.",
            headers={"Retry-After": str(max(1, math.ceil(retry_after)))},
        )
