"""
Admin access control for the /api/admin router.

Admins are listed in environment variables on the backend (Railway), never
in the frontend bundle:

- ``ADMIN_EMAILS``   comma-separated account emails (case-insensitive)
- ``ADMIN_USER_IDS`` comma-separated Supabase user ids (the JWT ``sub``),
  the stricter option since an id can never be re-registered by someone else

A user is an admin if either list matches. With both unset nobody is an
admin and every /api/admin/* route answers 403, so the panel is closed by
default.

``require_admin`` builds on ``require_user``: 401 without a valid session,
403 for a valid session that is not an admin.
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import Depends, HTTPException

from services.auth import require_user


def _env_list(name: str, lower: bool = False) -> set[str]:
    raw = os.getenv(name, "")
    items = {item.strip() for item in raw.split(",") if item.strip()}
    return {item.lower() for item in items} if lower else items


def is_admin(claims: dict[str, Any]) -> bool:
    """True if the verified token's user id or email is in the admin allow-lists."""
    user_id = str(claims.get("sub") or "")
    if user_id and user_id in _env_list("ADMIN_USER_IDS"):
        return True
    email = str(claims.get("email") or "").strip().lower()
    return bool(email) and email in _env_list("ADMIN_EMAILS", lower=True)


async def require_admin(claims: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    """FastAPI dependency: 401 without a session, 403 unless the user is an admin."""
    if not is_admin(claims):
        raise HTTPException(status_code=403, detail="Admin access required")
    return claims
