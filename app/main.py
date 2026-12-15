
from fastapi import FastAPI

from app.api.events import router as events_router
from app.api.answers import router as answers_router

app = FastAPI(
    title="Synq AI Procurement Pilot",
    description="Secure supplier payment terms lookup API",
    version="1.0.0",
)


@app.get("/health")
def health_check():
    return {"status": "healthy"}


app.include_router(events_router)
app.include_router(answers_router)