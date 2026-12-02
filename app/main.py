import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.responses import RedirectResponse

from app.config import get_settings
from app.llm import Analyzer, build_analyzer
from app.schemas import TicketIn, TicketOut
from app.store import TicketStore, build_store, init_with_retry

settings = get_settings()
logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("ticketlens")

_analyzer = build_analyzer(settings)
_store = build_store(settings.database_url)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    attempts = await init_with_retry(_store, settings.db_startup_timeout_seconds)
    log.info("started llm_mode=%s storage=%s storage_attempts=%d",
             settings.llm_mode, type(_store).__name__, attempts)
    yield
    await _store.close()


app = FastAPI(
    title="TicketLens",
    version="0.3.0",
    lifespan=lifespan,
    docs_url="/docs" if settings.docs_enabled else None,
    redoc_url=None,
    openapi_url="/openapi.json" if settings.docs_enabled else None,
)


def get_analyzer() -> Analyzer:
    return _analyzer


def get_store() -> TicketStore:
    return _store


@app.get("/", include_in_schema=False, response_model=None)
def root() -> RedirectResponse | dict:
    """The bare URL opens the interactive API docs where they are enabled."""
    if settings.docs_enabled:
        return RedirectResponse("/docs")
    return {"service": "ticketlens"}


@app.get("/healthz", tags=["ops"])
def healthz() -> dict:
    """Liveness: the process is up. Never checks dependencies, so a database
    outage does not make Kubernetes restart healthy pods."""
    return {"status": "ok"}


@app.get("/readyz", tags=["ops"])
async def readyz(store: Annotated[TicketStore, Depends(get_store)]) -> dict:
    """Readiness: storage is reachable, so this pod may receive traffic."""
    try:
        await store.ping()
    except Exception as err:
        log.warning("not ready: storage unreachable (%s)", type(err).__name__)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="Storage not reachable") from err
    return {"status": "ready", "llm_mode": settings.llm_mode, "storage": type(store).__name__}


@app.post("/tickets", response_model=TicketOut, status_code=status.HTTP_201_CREATED, tags=["tickets"])
async def create_ticket(
    ticket: TicketIn,
    analyzer: Annotated[Analyzer, Depends(get_analyzer)],
    store: Annotated[TicketStore, Depends(get_store)],
) -> TicketOut:
    ticket_id = f"TKT-{uuid.uuid4().hex[:8].upper()}"
    await store.create(ticket_id, ticket)  # saved first: a failed analysis never loses the ticket

    started = time.perf_counter()
    try:
        analysis = await analyzer.analyze(ticket)
    except Exception as err:
        log.exception("analysis failed ticket_id=%s", ticket_id)
        await store.mark_failed(ticket_id, f"{type(err).__name__}: {err}")
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, detail=f"Ticket {ticket_id} was saved but could not be analysed"
        ) from err
    latency_ms = int((time.perf_counter() - started) * 1000)

    result = await store.mark_analyzed(ticket_id, analysis, analyzer.model_id, latency_ms)
    log.info("ticket analysed ticket_id=%s category=%s priority=%s latency_ms=%d",
             ticket_id, result.category, result.priority, latency_ms)
    return result


@app.get("/tickets/{ticket_id}", response_model=TicketOut, tags=["tickets"])
async def get_ticket(ticket_id: str, store: Annotated[TicketStore, Depends(get_store)]) -> TicketOut:
    ticket = await store.get(ticket_id)
    if ticket is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Ticket not found")
    return ticket
