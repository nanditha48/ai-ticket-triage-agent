"""The LangGraph triage agent.

Graph shape:

    START -> classify -> prioritize -> route -> (conditional)
                                                 |-- Critical --> escalate      -> END
                                                 `-- otherwise -> draft_response -> END

Every node is a plain function that takes the current state and returns a dict
of the keys it wants to update. LangGraph merges that dict into the state and
passes it to the next node.
"""

import os
from typing import TypedDict

from dotenv import load_dotenv
from langchain_ollama import ChatOllama
from langgraph.graph import END, START, StateGraph

from backend.models import (
    Category,
    ClassificationResult,
    Priority,
    PriorityResult,
    ResponseDraft,
    TriageResult,
)
from backend.prompts import CLASSIFY_PROMPT, PRIORITIZE_PROMPT, RESPONSE_PROMPT

load_dotenv()

MODEL_NAME = os.getenv("LLM_MODEL", "llama3.1")
OLLAMA_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")

# Runs against a local Ollama server - no API key, no per-request cost.
# temperature=0 keeps triage decisions repeatable for the same ticket.
llm = ChatOllama(model=MODEL_NAME, temperature=0, base_url=OLLAMA_URL)

# Which team owns which category.
TEAM_ROUTING: dict[Category, str] = {
    Category.BILLING: "Billing Team",
    Category.TECHNICAL: "Engineering Support Team",
    Category.ACCOUNT: "Account Management Team",
    Category.GENERAL: "General Support Team",
}

ESCALATION_MESSAGE = (
    "This ticket has been escalated to a human support lead for immediate "
    "review. A team member will contact the customer directly. No automated "
    "reply was sent."
)


class TicketState(TypedDict):
    """Shared state passed from node to node through the graph."""

    subject: str
    body: str
    category: str
    priority: str
    team: str
    needs_human: bool
    suggested_response: str
    reasoning: str


# --------------------------------------------------------------------------- #
# Nodes
# --------------------------------------------------------------------------- #


def classify(state: TicketState) -> dict:
    """Ask the LLM which category the ticket belongs to."""
    structured_llm = llm.with_structured_output(ClassificationResult)
    result: ClassificationResult = structured_llm.invoke(
        CLASSIFY_PROMPT.format(subject=state["subject"], body=state["body"])
    )
    return {
        "category": result.category.value,
        "reasoning": f"Category: {result.reasoning}",
    }


def prioritize(state: TicketState) -> dict:
    """Ask the LLM how urgent the ticket is, given its category."""
    structured_llm = llm.with_structured_output(PriorityResult)
    result: PriorityResult = structured_llm.invoke(
        PRIORITIZE_PROMPT.format(
            subject=state["subject"],
            body=state["body"],
            category=state["category"],
        )
    )
    return {
        "priority": result.priority.value,
        "reasoning": f"{state['reasoning']} | Priority: {result.reasoning}",
    }


def route(state: TicketState) -> dict:
    """Map the category to an owning team. Pure Python, no LLM call."""
    category = Category(state["category"])
    return {"team": TEAM_ROUTING.get(category, "General Support Team")}


def escalate(state: TicketState) -> dict:
    """Critical path: flag for a human instead of auto-replying."""
    return {
        "needs_human": True,
        "suggested_response": ESCALATION_MESSAGE,
    }


def draft_response(state: TicketState) -> dict:
    """Non-critical path: have the LLM write a polite customer reply."""
    structured_llm = llm.with_structured_output(ResponseDraft)
    result: ResponseDraft = structured_llm.invoke(
        RESPONSE_PROMPT.format(
            subject=state["subject"],
            body=state["body"],
            category=state["category"],
            priority=state["priority"],
            team=state["team"],
        )
    )
    return {
        "needs_human": False,
        "suggested_response": result.suggested_response,
    }


# --------------------------------------------------------------------------- #
# Conditional edge
# --------------------------------------------------------------------------- #


def needs_escalation(state: TicketState) -> str:
    """Decide which node runs after `route`.

    Returns a string key that `add_conditional_edges` looks up in its mapping.
    """
    if state["priority"] == Priority.CRITICAL.value:
        return "escalate"
    return "draft_response"


# --------------------------------------------------------------------------- #
# Graph construction (compiled once at import time)
# --------------------------------------------------------------------------- #


def build_graph():
    """Wire the nodes and edges together and compile the graph."""
    graph = StateGraph(TicketState)

    graph.add_node("classify", classify)
    graph.add_node("prioritize", prioritize)
    graph.add_node("route", route)
    graph.add_node("escalate", escalate)
    graph.add_node("draft_response", draft_response)

    graph.add_edge(START, "classify")
    graph.add_edge("classify", "prioritize")
    graph.add_edge("prioritize", "route")

    graph.add_conditional_edges(
        "route",
        needs_escalation,
        {
            "escalate": "escalate",
            "draft_response": "draft_response",
        },
    )

    graph.add_edge("escalate", END)
    graph.add_edge("draft_response", END)

    return graph.compile()


# Compiling is cheap but not free - do it once when the module is imported so
# every API request reuses the same compiled graph.
triage_graph = build_graph()


def triage_ticket(subject: str, body: str) -> TriageResult:
    """Run one ticket through the graph and return the final result."""
    initial_state: TicketState = {
        "subject": subject,
        "body": body,
        "category": "",
        "priority": "",
        "team": "",
        "needs_human": False,
        "suggested_response": "",
        "reasoning": "",
    }

    final_state = triage_graph.invoke(initial_state)

    return TriageResult(
        subject=final_state["subject"],
        body=final_state["body"],
        category=Category(final_state["category"]),
        priority=Priority(final_state["priority"]),
        team=final_state["team"],
        needs_human=final_state["needs_human"],
        suggested_response=final_state["suggested_response"],
        reasoning=final_state["reasoning"],
    )
