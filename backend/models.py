"""Pydantic models and enums shared by the agent and the API.

Two groups of models live here:

1. LLM output schemas (ClassificationResult, PriorityResult, ResponseDraft).
   These are handed to `.with_structured_output(...)` so the model is forced to
   return valid JSON that maps onto these fields - no manual text parsing.
2. API schemas (TicketRequest, TriageResult). FastAPI uses these to validate
   the incoming request body and to serialize the response.
"""

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class Category(str, Enum):
    """The support queue a ticket belongs to."""

    BILLING = "Billing"
    TECHNICAL = "Technical"
    ACCOUNT = "Account"
    GENERAL = "General"


class Priority(str, Enum):
    """How urgently a ticket needs attention."""

    LOW = "Low"
    MEDIUM = "Medium"
    HIGH = "High"
    CRITICAL = "Critical"


# --------------------------------------------------------------------------- #
# LLM structured-output schemas
# --------------------------------------------------------------------------- #


class ClassificationResult(BaseModel):
    """What the LLM must return from the classification step."""

    category: Category = Field(
        ..., description="The single best category for this support ticket."
    )
    reasoning: str = Field(
        ..., description="One or two sentences explaining why this category was chosen."
    )


class PriorityResult(BaseModel):
    """What the LLM must return from the prioritization step."""

    priority: Priority = Field(
        ..., description="The urgency level for this support ticket."
    )
    reasoning: str = Field(
        ..., description="One or two sentences explaining why this priority was chosen."
    )


class ResponseDraft(BaseModel):
    """What the LLM must return from the reply-drafting step."""

    suggested_response: str = Field(
        ..., description="A polite, ready-to-send reply to the customer."
    )


# --------------------------------------------------------------------------- #
# API schemas
# --------------------------------------------------------------------------- #


class TicketRequest(BaseModel):
    """Request body for POST /triage."""

    subject: str = Field(..., description="The ticket subject line.")
    body: str = Field(..., description="The full ticket body written by the customer.")


class TriageResult(BaseModel):
    """Response body for POST /triage - the final state of the agent run."""

    subject: str
    body: str
    category: Category
    priority: Priority
    team: str
    needs_human: bool
    suggested_response: str
    reasoning: str
    error: Optional[str] = None
