"""LineSight API entry point.

Each module (time study, line planning, quality, measurement, workflows) adds its
own router under app/routers/ and is included here.
"""

import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.alerts.schedule import run_due
from app.config import settings
from app.db import get_store
from app.routers import (
    agents,
    approvals,
    audit,
    auth,
    dashboard,
    line_planning,
    measurement,
    production,
    quality,
    styles,
    time_study,
    workflows,
)

log = logging.getLogger("uvicorn.error")


async def _scheduler_loop(interval_s: float) -> None:
    """In-process timer for local demos (SCHEDULER_INTERVAL_S). Use Cloud Scheduler when deployed:
    with several instances each would run this loop."""
    while True:
        await asyncio.sleep(interval_s)
        try:
            result = await run_in_threadpool(run_due, get_store())
            if result["anything_happened"]:
                log.info("scheduler: %s run(s), delivery %s", len(result["runs"]), result["delivery"])
        except Exception:
            log.exception("scheduler check failed")


@asynccontextmanager
async def lifespan(_: FastAPI):
    task = None
    if settings.scheduler_interval_s > 0:
        log.info("Checking for due workflows every %ss", settings.scheduler_interval_s)
        task = asyncio.create_task(_scheduler_loop(settings.scheduler_interval_s))
    yield
    if task:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(title="LineSight API", version=__version__, lifespan=lifespan)

if settings.auth_mode == "dev":
    log.warning(
        "AUTH_MODE=dev: X-Dev-User headers are accepted without a token. Never use this outside your own machine."
    )

app.middleware("http")(time_study.reject_oversized_uploads)


class StripApiPrefix:
    """Accept /api/... too: Firebase Hosting forwards /api/** to Cloud Run without removing the prefix."""

    def __init__(self, app_):
        self.app = app_

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            path = scope.get("path", "")
            if path == "/api" or path.startswith("/api/"):
                scope = {**scope, "path": path[4:] or "/", "raw_path": (path[4:] or "/").encode()}
        await self.app(scope, receive, send)


app.add_middleware(StripApiPrefix)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "linesight-api", "version": __version__}


for module in (
    auth,
    styles,
    time_study,
    line_planning,
    quality,
    measurement,
    workflows,
    approvals,
    agents,
    audit,
    dashboard,
    production,
):
    app.include_router(module.router)
