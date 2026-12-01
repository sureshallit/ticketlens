"""Request and response shapes. Pydantic validates both what callers send
and what the LLM returns, so a bad model answer never reaches the caller."""
from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


class Category(StrEnum):
    BILLING = "Billing"
    TECHNICAL = "Technical"
    ACCOUNT = "Account"
    BUG = "Bug"
    FEATURE_REQUEST = "Feature Request"
    GENERAL = "General"


class Priority(StrEnum):
    LOW = "Low"
    MEDIUM = "Medium"
    HIGH = "High"
    URGENT = "Urgent"


class TicketIn(BaseModel):
    """A ticket as a customer or another system submits it."""
    subject: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=10, max_length=20000)
    customer_email: str | None = Field(default=None, max_length=255, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    channel: Literal["web", "email", "chat", "phone"] = "web"

    model_config = {
        "json_schema_extra": {
            "examples": [{
                "subject": "Charged twice for my subscription",
                "description": "Hi, I was billed twice this month for the Pro plan. Please refund one of the charges.",
                "customer_email": "jane@example.com",
                "channel": "email",
            }]
        }
    }


class TicketAnalysis(BaseModel):
    """What the LLM must return. Anything else is rejected."""
    category: Category
    priority: Priority
    summary: str = Field(min_length=5, max_length=500)
    suggested_response: str = Field(min_length=10, max_length=4000)


class TicketOut(BaseModel):
    """A stored ticket. The analysis fields stay empty until the analysis succeeds."""
    ticket_id: str
    status: Literal["RECEIVED", "ANALYZED", "FAILED"]
    subject: str
    channel: str
    category: Category | None = None
    priority: Priority | None = None
    summary: str | None = None
    suggested_response: str | None = None
    model_id: str | None = None
    latency_ms: int | None = None
    created_at: datetime
