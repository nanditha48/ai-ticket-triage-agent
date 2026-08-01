"""FastAPI application exposing the triage agent over HTTP.

Endpoints:
    GET  /health  -> liveness check plus the model name in use
    POST /triage  -> run a ticket through the LangGraph agent
"""

import os

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException

from backend.agent import triage_ticket
from backend.models import TicketRequest, TriageResult

load_dotenv()

app = FastAPI(
    title="AI Support Ticket Triage Agent",
    description="Classifies, prioritizes, routes, and answers support tickets.",
    version="1.0.0",
)


@app.get("/health")
def health() -> dict:
    """Simple liveness probe used by the Streamlit UI and by deploy checks."""
    return {
        "status": "ok",
        "model": os.getenv("LLM_MODEL", "llama3.1"),
        "ollama_url": os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
    }


@app.post("/triage", response_model=TriageResult)
def triage(request: TicketRequest) -> TriageResult:
    """Triage a single support ticket."""
    subject = request.subject.strip()
    body = request.body.strip()

    # An empty body gives the LLM nothing to work with - reject it early
    # instead of burning a request and getting a hallucinated category.
    if not body:
        raise HTTPException(
            status_code=400,
            detail="Ticket body cannot be empty. Please describe the issue.",
        )

    if not subject:
        subject = "(no subject)"

    try:
        return triage_ticket(subject, body)
    except Exception as exc:  # noqa: BLE001 - surface any LLM/network failure
        raise HTTPException(
            status_code=500, detail=f"Triage failed: {exc}"
        ) from exc
