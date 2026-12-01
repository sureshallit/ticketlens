"""Ticket analysers. The API depends on the Analyzer interface, not on a
provider, so the fake (local, tests, CI) and Bedrock (dev, prod) are
interchangeable through one setting: TICKETLENS_LLM_MODE."""
from typing import Protocol

from app.config import Settings
from app.schemas import Category, Priority, TicketAnalysis, TicketIn


class Analyzer(Protocol):
    model_id: str

    async def analyze(self, ticket: TicketIn) -> TicketAnalysis: ...


class FakeAnalyzer:
    """Keyword rules that return a plausible analysis. No network, no cost."""

    model_id = "fake-rules-v1"

    async def analyze(self, ticket: TicketIn) -> TicketAnalysis:
        text = f"{ticket.subject} {ticket.description}".lower()

        def has(*words: str) -> bool:
            return any(w in text for w in words)

        if has("charge", "refund", "invoice", "billing", "payment"):
            category = Category.BILLING
        elif has("password", "login", "log in", "account", "locked"):
            category = Category.ACCOUNT
        elif has("error", "crash", "bug", "broken", "exception"):
            category = Category.BUG
        elif has("feature", "would be nice", "suggestion", "add support"):
            category = Category.FEATURE_REQUEST
        elif has("slow", "timeout", "install", "configure", "api"):
            category = Category.TECHNICAL
        else:
            category = Category.GENERAL

        if has("urgent", "asap", "outage", "down", "production"):
            priority = Priority.URGENT
        elif has("refund", "charged twice", "cannot", "can't", "locked"):
            priority = Priority.HIGH
        elif category == Category.FEATURE_REQUEST:
            priority = Priority.LOW
        else:
            priority = Priority.MEDIUM

        return TicketAnalysis(
            category=category,
            priority=priority,
            summary=f"{category.value} issue: {ticket.subject.strip()}"[:500],
            suggested_response=(
                "Hi, thank you for contacting us. We have received your request about "
                f"\"{ticket.subject.strip()}\" and a member of our {category.value.lower()} "
                "team will look into it and get back to you shortly."
            ),
        )


def build_analyzer(settings: Settings) -> Analyzer:
    if settings.llm_mode == "fake":
        return FakeAnalyzer()
    raise NotImplementedError("Bedrock analyser comes in the next step")
