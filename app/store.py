"""Where tickets are kept. MemoryStore when no database is configured,
SqlStore (MySQL via SQLAlchemy + asyncmy) when TICKETLENS_DATABASE_URL is set.
The API only knows the TicketStore interface."""
import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models import Base, TicketRow, utcnow
from app.schemas import TicketAnalysis, TicketIn, TicketOut


def to_out(row: TicketRow) -> TicketOut:
    return TicketOut(
        ticket_id=row.id, status=row.status, subject=row.subject, channel=row.channel,
        category=row.category, priority=row.priority, summary=row.summary,
        suggested_response=row.suggested_response, model_id=row.model_id,
        latency_ms=row.latency_ms, created_at=row.created_at,
    )


def new_row(ticket_id: str, ticket: TicketIn) -> TicketRow:
    now = utcnow()
    return TicketRow(
        id=ticket_id, subject=ticket.subject, description=ticket.description,
        customer_email=ticket.customer_email, channel=ticket.channel,
        status="RECEIVED", created_at=now, updated_at=now,
    )


def apply_analysis(row: TicketRow, analysis: TicketAnalysis, model_id: str, latency_ms: int) -> None:
    row.status = "ANALYZED"
    row.category = analysis.category.value
    row.priority = analysis.priority.value
    row.summary = analysis.summary
    row.suggested_response = analysis.suggested_response
    row.model_id = model_id
    row.latency_ms = latency_ms
    row.updated_at = utcnow()


def apply_failure(row: TicketRow, error: str) -> None:
    row.status = "FAILED"
    row.error = error[:500]
    row.updated_at = utcnow()


class TicketStore(Protocol):
    async def init(self) -> None: ...
    async def close(self) -> None: ...
    async def ping(self) -> None: ...
    async def create(self, ticket_id: str, ticket: TicketIn) -> None: ...
    async def mark_analyzed(
        self, ticket_id: str, analysis: TicketAnalysis, model_id: str, latency_ms: int
    ) -> TicketOut: ...
    async def mark_failed(self, ticket_id: str, error: str) -> None: ...
    async def get(self, ticket_id: str) -> TicketOut | None: ...


class MemoryStore:
    """Keeps tickets in a dict. For tests and quick local runs; lost on restart."""

    def __init__(self) -> None:
        self._rows: dict[str, TicketRow] = {}

    async def init(self) -> None:
        pass

    async def close(self) -> None:
        pass

    async def ping(self) -> None:
        pass

    async def create(self, ticket_id: str, ticket: TicketIn) -> None:
        self._rows[ticket_id] = new_row(ticket_id, ticket)

    async def mark_analyzed(
        self, ticket_id: str, analysis: TicketAnalysis, model_id: str, latency_ms: int
    ) -> TicketOut:
        row = self._rows[ticket_id]
        apply_analysis(row, analysis, model_id, latency_ms)
        return to_out(row)

    async def mark_failed(self, ticket_id: str, error: str) -> None:
        apply_failure(self._rows[ticket_id], error)

    async def get(self, ticket_id: str) -> TicketOut | None:
        row = self._rows.get(ticket_id)
        return to_out(row) if row else None


class SqlStore:
    """Keeps tickets in MySQL."""

    def __init__(self, url: str) -> None:
        # A small pool per pod: 5 + 5 overflow. With N pods that is at most 10*N connections.
        self.engine = create_async_engine(url, pool_size=5, max_overflow=5, pool_pre_ping=True, pool_recycle=1800)
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)

    async def init(self) -> None:
        # Creates the table if it does not exist. A production setup would run
        # Alembic migrations as a separate Kubernetes Job instead.
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    async def close(self) -> None:
        await self.engine.dispose()

    async def ping(self) -> None:
        async with self.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

    async def create(self, ticket_id: str, ticket: TicketIn) -> None:
        async with self.sessions() as session:
            session.add(new_row(ticket_id, ticket))
            await session.commit()

    async def mark_analyzed(
        self, ticket_id: str, analysis: TicketAnalysis, model_id: str, latency_ms: int
    ) -> TicketOut:
        async with self.sessions() as session:
            row = await session.get(TicketRow, ticket_id)
            apply_analysis(row, analysis, model_id, latency_ms)
            await session.commit()
            return to_out(row)

    async def mark_failed(self, ticket_id: str, error: str) -> None:
        async with self.sessions() as session:
            row = await session.get(TicketRow, ticket_id)
            if row is not None:
                apply_failure(row, error)
                await session.commit()

    async def get(self, ticket_id: str) -> TicketOut | None:
        async with self.sessions() as session:
            row = await session.get(TicketRow, ticket_id)
            return to_out(row) if row else None


async def init_with_retry(
    store: TicketStore,
    timeout_seconds: float,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> int:
    """Run store.init(), retrying with a growing pause (1, 2, 4, 5, 5... s) until it works
    or timeout_seconds have passed. Returns the number of attempts it took."""
    log = logging.getLogger("ticketlens.store")
    deadline = time.monotonic() + timeout_seconds
    attempt = 0
    while True:
        attempt += 1
        try:
            await store.init()
            return attempt
        except Exception as err:
            if time.monotonic() >= deadline:
                log.error("storage still unreachable after %d attempts, giving up", attempt)
                raise
            pause = min(2 ** (attempt - 1), 5)
            log.warning("storage not reachable yet (attempt %d, %s); retrying in %ds",
                        attempt, type(err).__name__, pause)
            await sleep(pause)


def build_store(database_url: str | None) -> TicketStore:
    return SqlStore(database_url) if database_url else MemoryStore()
