import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from routers import admin, combos, lottery, multisport, notifications, public, sports
from services.admin_auth import require_admin
from services.auth import require_user
from services.fixtures_aggregator import refresh_all_fixtures
from services.multisport_aggregator import warm_multisport_caches
from services.prediction_precompute import precompute_predictions
from services.rate_limit import guest_rate_limit
from services.results_resolver import resolve_pending_predictions

# Without this, the root logger stays at Python's default WARNING level and
# every logger.info() call app-wide (fixture/prediction fetch progress,
# rate-limiter waits, the precompute job's "wrote N predictions" summary)
# is silently dropped — only warnings/errors ever reach Railway's log
# stream, which made this app's background jobs impossible to verify.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

scheduler = AsyncIOScheduler()

# Applied to every job: a late tick still runs instead of being dropped
# (misfire_grace_time), a burst of missed ticks collapses into one run
# instead of stacking up (coalesce), and a slow run can't overlap with the
# next tick (max_instances). Previously the defaults (grace=1s, no coalesce,
# unlimited instances) caused APScheduler to silently skip runs that started
# even slightly late — see the "was missed by 0:00:01" log from the incident.
_JOB_DEFAULTS = dict(misfire_grace_time=60, coalesce=True, max_instances=1)


async def _startup_fixtures_then_predictions() -> None:
    """
    precompute_predictions() now reads fixtures from refresh_all_fixtures()'s
    shared cache instead of fetching them again itself (see
    prediction_precompute.py), so on a cold start it must run after the
    cache has been populated at least once — otherwise it finds an empty
    cache and precomputes nothing. Both still run as one background task so
    neither blocks the app from becoming ready for the healthcheck.
    """
    await refresh_all_fixtures()
    await precompute_predictions()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # First pass shortly after boot (once fixtures are warming up), then every
    # 3 hours. Without next_run_time, each redeploy reset the 3-hour countdown,
    # so frequent deploys meant predictions were never resolved.
    scheduler.add_job(
        resolve_pending_predictions, "interval", hours=3, id="resolve_predictions",
        next_run_time=datetime.now(timezone.utc) + timedelta(minutes=2), **_JOB_DEFAULTS,
    )
    scheduler.add_job(refresh_all_fixtures, "interval", minutes=10, id="refresh_all_fixtures", **_JOB_DEFAULTS)
    scheduler.add_job(precompute_predictions, "interval", minutes=30, id="precompute_predictions", **_JOB_DEFAULTS)
    scheduler.start()
    # Exposed so the admin panel can show each job's next run time.
    app.state.scheduler = scheduler
    asyncio.create_task(_startup_fixtures_then_predictions())
    # Fill each served league once (ESPN: day-by-day season read; api-sports:
    # one call per league), then on-demand refresh only (stale-while-revalidate)
    # — no recurring job, to protect upstream quotas.
    asyncio.create_task(warm_multisport_caches())
    yield
    scheduler.shutdown()


app = FastAPI(title="SportPredict API", version="1.0.0", lifespan=lifespan)

# Capacitor's WebView origins: Android serves the bundled app from
# https://localhost (androidScheme default since Capacitor 6), iOS from
# capacitor://localhost. Without them every API call from the APK is blocked
# by CORS. Auth is a Bearer header (no cookies), so allowing them is safe.
_CAPACITOR_ORIGINS = ["https://localhost", "capacitor://localhost"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "https://gambling-liart-rho.vercel.app", *_CAPACITOR_ORIGINS],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Health stays public: registered on the app before the (now protected)
# sports router so these routes match first; /health is a short alias.
app.add_api_route("/api/sports/health", sports.health, methods=["GET"], tags=["health"])
app.add_api_route("/health", sports.health, methods=["GET"], tags=["health"])

# Guests (no session) only get fixtures + bookmaker odds, rate-limited per IP.
app.include_router(public.router, prefix="/api/public", dependencies=[Depends(guest_rate_limit)])

# Everything else requires a valid, non-anonymous Supabase session.
_auth = [Depends(require_user)]
app.include_router(sports.router, prefix="/api/sports", dependencies=_auth)
app.include_router(lottery.router, prefix="/api/lottery", dependencies=_auth)
# Manual resolution burns football-data.org quota: admins only.
app.include_router(notifications.router, prefix="/api/notifications", dependencies=[Depends(require_admin)])
app.include_router(multisport.router, prefix="/api/multisport", dependencies=_auth)
app.include_router(combos.router, prefix="/api/combos", dependencies=_auth)
# Per-route auth inside: /me needs a session, everything else an admin.
app.include_router(admin.router, prefix="/api/admin")


@app.get("/")
def root():
    return {"status": "ok", "version": "1.0.0"}

# Run with: uvicorn main:app --reload --port 8000
