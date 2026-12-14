"""
Admin panel API (issue #10).

Endpoints
---------
GET  /api/admin/me              Any signed-in user: am I an admin? (drives the nav link)
GET  /api/admin/overview        Admin: model, background jobs, API quotas, caches, config
GET  /api/admin/stats           Admin: users, predictions, accuracy, per-user activity
POST /api/admin/jobs/{job}      Admin: start a background job now (202, runs in background)

Who is an admin is configured with ADMIN_EMAILS / ADMIN_USER_IDS on the
backend (see services/admin_auth.py). Nothing here returns secret values:
configuration is reported as "set / not set" only.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from services import api_sports, multisport_aggregator, odds_cache
from services.admin_auth import is_admin, require_admin
from services.admin_stats import collect_stats
from services.auth import require_user
from services.fixtures_aggregator import get_cached_fixtures, refresh_all_fixtures
from services.job_status import get_status as get_job_status
from services.prediction import get_model_status, reload_model
from services.prediction_precompute import precompute_predictions
from services.results_resolver import resolve_pending_predictions
from services.supabase_admin import get_admin_client

logger = logging.getLogger(__name__)

router = APIRouter()

# Environment variables whose presence (never value) is shown in the panel.
_CONFIG_KEYS = [
    "FOOTBALL_DATA_KEY", "ODDS_API_KEY", "API_SPORTS_API_KEY", "ANTHROPIC_API_KEY",
    "SUPABASE_URL", "SUPABASE_SERVICE_KEY", "VAPID_PRIVATE_KEY",
]


async def _reload_model_job() -> bool:
    return await run_in_threadpool(reload_model)


# Jobs an admin may start by hand. Each one is the same function the
# scheduler in main.py runs, so a manual run behaves exactly like a tick.
JOBS: dict[str, dict[str, Any]] = {
    "refresh_fixtures": {"label": "Rafraîchir les matchs (football-data.org)", "run": refresh_all_fixtures},
    "precompute_predictions": {"label": "Recalculer les prédictions", "run": precompute_predictions},
    "resolve_predictions": {"label": "Résoudre les pronostics en attente", "run": resolve_pending_predictions},
    "reload_model": {"label": "Recharger le modèle ML", "run": _reload_model_job},
}

# In-process state of manual runs (single Railway instance, like job_status).
_manual_runs: dict[str, dict[str, Any]] = {}
_tasks: set[asyncio.Task] = set()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


async def _run_job(name: str, func: Callable[[], Awaitable[Any]]) -> None:
    try:
        result = await func()
        _manual_runs[name].update(running=False, finished_at=_now_iso(), result=result, error=None)
    except Exception as exc:  # noqa: BLE001 — surface any failure in the panel
        logger.exception("admin: manual job %s failed", name)
        _manual_runs[name].update(running=False, finished_at=_now_iso(), error=str(exc) or type(exc).__name__)


def _scheduled_jobs(request: Request) -> list[dict[str, Any]]:
    scheduler = getattr(request.app.state, "scheduler", None)
    if scheduler is None:
        return []
    return [
        {"id": job.id, "next_run_at": job.next_run_time.isoformat() if job.next_run_time else None}
        for job in scheduler.get_jobs()
    ]


@router.get("/me", summary="Whether the signed-in user is an admin")
async def me(claims: dict = Depends(require_user)) -> dict[str, Any]:
    return {"is_admin": is_admin(claims), "email": claims.get("email")}


@router.get("/overview", summary="Pipeline health, quotas and caches", dependencies=[Depends(require_admin)])
async def overview(request: Request) -> dict[str, Any]:
    fixtures = get_cached_fixtures()
    return {
        "generated_at": _now_iso(),
        "model": get_model_status(),
        "jobs": get_job_status(),
        "scheduler": _scheduled_jobs(request),
        "manual_jobs": [
            {"id": name, "label": job["label"], **_manual_runs.get(name, {"running": False})}
            for name, job in JOBS.items()
        ],
        "fixtures_cache": {"count": len(fixtures["fixtures"]), "updated_at": fixtures["updated_at"]},
        "quotas": {
            "api_sports": api_sports.quota_status(),
            "odds_api": odds_cache.usage_status(),
        },
        "multisport": {"enabled": multisport_aggregator.ENABLED, "leagues": multisport_aggregator.cache_status()},
        "odds_cache": odds_cache.cache_status()["keys"],
        "config": {key: bool(os.getenv(key)) for key in _CONFIG_KEYS},
    }


@router.get("/stats", summary="Users and predictions statistics", dependencies=[Depends(require_admin)])
async def stats() -> dict[str, Any]:
    client = get_admin_client()
    if client is None:
        raise HTTPException(status_code=503, detail="Supabase admin client not configured")
    try:
        return await run_in_threadpool(collect_stats, client)
    except Exception as exc:  # noqa: BLE001 — report instead of a bare 500
        logger.exception("admin: stats query failed")
        raise HTTPException(status_code=502, detail=f"Supabase query failed: {exc}") from None


@router.post("/jobs/{job}", status_code=202, summary="Start a background job now", dependencies=[Depends(require_admin)])
async def start_job(job: str) -> dict[str, Any]:
    spec = JOBS.get(job)
    if spec is None:
        raise HTTPException(status_code=404, detail=f"Unknown job '{job}'")
    if _manual_runs.get(job, {}).get("running"):
        raise HTTPException(status_code=409, detail="Job already running")

    _manual_runs[job] = {"running": True, "started_at": _now_iso(), "finished_at": None, "result": None, "error": None}
    # Some jobs take minutes (football-data.org allows 10 calls/min), so the
    # request returns at once and the panel polls /overview for the outcome.
    task = asyncio.create_task(_run_job(job, spec["run"]))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return {"id": job, **_manual_runs[job]}
