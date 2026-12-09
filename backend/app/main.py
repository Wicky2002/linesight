"""LineSight API entry point.

Each module (time study, line planning, quality, measurement, workflows) adds its
own router under app/routers/ and is included here.
"""

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.config import settings
from app.routers import approvals, audit, auth, line_planning, quality, styles, time_study, workflows

app = FastAPI(title="LineSight API", version=__version__)

if settings.auth_mode == "dev":
    logging.getLogger("uvicorn.error").warning(
        "AUTH_MODE=dev: X-Dev-User headers are accepted without a token. Never use this outside your own machine."
    )

app.middleware("http")(time_study.reject_oversized_uploads)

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


for module in (auth, styles, time_study, line_planning, quality, workflows, approvals, audit):
    app.include_router(module.router)
