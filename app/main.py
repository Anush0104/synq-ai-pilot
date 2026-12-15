
from fastapi import FastAPI, HTTPException
from sqlalchemy import text

from app.api.events import router as events_router
from app.api.answers import router as answers_router
from app.db.database import engine


app = FastAPI(
    title="Synq AI Procurement Pilot",
    description="Secure supplier payment terms lookup API",
    version="1.0.0",
)


@app.get("/health")
def health_check():
    return {"status": "healthy"}


@app.get("/ready")
def readiness_check():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return {"status": "ready", "database": "connected"}
    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Service temporarily unavailable",
        )


app.include_router(events_router)
app.include_router(answers_router)

