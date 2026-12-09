"""LineSight API entry point.

Each module (time study, line planning, quality, measurement, workflows) adds its
own router under app/routers/ and is included here.
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.config import settings
from app.routers import quality, workflows

app = FastAPI(title="LineSight API", version=__version__)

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


app.include_router(quality.router)
app.include_router(workflows.router)
