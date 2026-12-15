
from fastapi import FastAPI

app = FastAPI(
    title="Synq AI Procurement Pilot",
    description="Secure supplier payment terms lookup API",
    version="1.0.0",
)


@app.get("/health")
def health_check():
    return {"status": "healthy"}
