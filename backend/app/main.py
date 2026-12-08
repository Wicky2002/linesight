"""LineSight API entry point.

Each module (time study, line planning, quality, measurement, workflows) adds its
own router under app/routers/ and is included here.
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.config import settings
from app.routers import measurement as measurement_router

app = FastAPI(title="LineSight API", version=__version__)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(measurement_router.router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "linesight-api", "version": __version__}
