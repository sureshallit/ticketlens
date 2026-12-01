"""Request and response shapes. Pydantic validates both what callers send
and what the LLM returns, so a bad model answer never reaches the caller."""
from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class Category(str, Enum):
    BILLING = "Billing"
    TECHNICAL = "Technical"
    ACCOUNT = "Account"
    BUG = "Bug"
    FEATURE_REQUEST = "Feature Request"
    GENERAL = "General"


class Priority(str, Enum):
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


class TicketOut(TicketAnalysis):
    """What the API returns for an analysed ticket."""
    ticket_id: str
    status: Literal["ANALYZED", "FAILED"]
    model_id: str
    latency_ms: int
    created_at: datetime
