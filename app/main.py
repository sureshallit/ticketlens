import logging
import time
import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, status

from app.config import get_settings
from app.llm import Analyzer, build_analyzer
from app.schemas import TicketIn, TicketOut

settings = get_settings()
logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("ticketlens")

app = FastAPI(
    title="TicketLens",
    version="0.1.0",
    docs_url="/docs" if settings.docs_enabled else None,
    redoc_url=None,
    openapi_url="/openapi.json" if settings.docs_enabled else None,
)

_analyzer = build_analyzer(settings)
_tickets: dict[str, TicketOut] = {}  # replaced by RDS MySQL in a later step


def get_analyzer() -> Analyzer:
    return _analyzer


@app.get("/healthz", tags=["ops"])
def healthz() -> dict:
    """Liveness: the process is up."""
    return {"status": "ok"}


@app.get("/readyz", tags=["ops"])
def readyz() -> dict:
    """Readiness: the app can serve requests (will also check the database later)."""
    return {"status": "ready", "llm_mode": settings.llm_mode}


@app.post("/tickets", response_model=TicketOut, status_code=status.HTTP_201_CREATED, tags=["tickets"])
async def create_ticket(ticket: TicketIn, analyzer: Annotated[Analyzer, Depends(get_analyzer)]) -> TicketOut:
    ticket_id = f"TKT-{uuid.uuid4().hex[:8].upper()}"
    started = time.perf_counter()
    try:
        analysis = await analyzer.analyze(ticket)
    except Exception as err:
        log.exception("analysis failed ticket_id=%s", ticket_id)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=f"Could not analyse ticket {ticket_id}") from err
    latency_ms = int((time.perf_counter() - started) * 1000)

    result = TicketOut(
        **analysis.model_dump(),
        ticket_id=ticket_id,
        status="ANALYZED",
        model_id=analyzer.model_id,
        latency_ms=latency_ms,
        created_at=datetime.now(UTC),
    )
    _tickets[ticket_id] = result
    log.info("ticket analysed ticket_id=%s category=%s priority=%s latency_ms=%d",
             ticket_id, result.category.value, result.priority.value, latency_ms)
    return result


@app.get("/tickets/{ticket_id}", response_model=TicketOut, tags=["tickets"])
async def get_ticket(ticket_id: str) -> TicketOut:
    if ticket_id not in _tickets:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Ticket not found")
    return _tickets[ticket_id]
