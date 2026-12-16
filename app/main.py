import logging
import time

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.answers import router as answers_router
from app.api.events import router as events_router
from app.core.config import settings
from app.db.database import engine


logging.basicConfig(
    level=settings.log_level,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
log = logging.getLogger("synq.http")

# Alembic head this build expects. /ready fails if the database is behind,
# which catches "new code deployed, migration not run".
EXPECTED_MIGRATION = "b7d1c2e4a901"

app = FastAPI(
    title="Synq AI Procurement Pilot",
    description="Supplier payment terms with evidence",
    version="1.1.0",
)


@app.middleware("http")
async def access_log(request: Request, call_next):
    # Method, path, status and timing only. Never bodies or headers, so
    # tokens, excerpts and supplier names stay out of logs.
    start = time.perf_counter()
    response = await call_next(request)
    log.info(
        "%s %s -> %s %.1fms",
        request.method,
        request.url.path,
        response.status_code,
        (time.perf_counter() - start) * 1000,
    )
    return response


@app.get("/health")
def health_check():
    """Liveness: the process is up. Does not touch the database."""
    return {"status": "healthy"}


@app.get("/ready")
def readiness_check():
    """Readiness: database reachable AND schema at the expected migration."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            version = conn.scalar(text("SELECT version_num FROM alembic_version"))
    except Exception as exc:  # noqa: BLE001
        log.warning("readiness failed: %s", type(exc).__name__)
        return JSONResponse(
            status_code=503,
            content={"status": "not_ready", "database": "unreachable"},
        )

    if version != EXPECTED_MIGRATION:
        return JSONResponse(
            status_code=503,
            content={
                "status": "not_ready",
                "database": "connected",
                "migration": version,
                "expected_migration": EXPECTED_MIGRATION,
            },
        )
    return {"status": "ready", "database": "connected", "migration": version}


app.include_router(events_router)
app.include_router(answers_router)
