from fastapi import FastAPI

app = FastAPI(title="TicketLens", version="0.1.0")


@app.get("/healthz")
def healthz() -> dict:
    """Liveness check: the process is up and answering."""
    return {"status": "ok"}
