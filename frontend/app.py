"""Streamlit UI for the AI Support Ticket Triage Agent.

This file holds no AI logic at all. It collects a subject and body, POSTs them
to the FastAPI backend, and renders whatever comes back.
"""

import requests
import streamlit as st

API_URL = "http://localhost:8000/triage"
REQUEST_TIMEOUT = 90  # seconds - several LLM calls happen per ticket

PRIORITY_COLORS = {
    "Low": "🟢",
    "Medium": "🟡",
    "High": "🟠",
    "Critical": "🔴",
}

SAMPLE_TICKET = (
    "I was charged $299 twice for my Pro subscription this month. "
    "My card statement shows both charges on the same day. "
    "Can you refund the duplicate charge?"
)

st.set_page_config(page_title="AI Ticket Triage Agent", page_icon="🎫")

st.title("🎫 AI Support Ticket Triage Agent")
st.caption(
    "Classifies the ticket, assigns a priority, routes it to a team, and either "
    "drafts a reply or escalates to a human."
)

with st.form("ticket_form"):
    subject = st.text_input("Subject", placeholder="Double charged for Pro plan")
    body = st.text_area("Ticket body", height=180, placeholder=SAMPLE_TICKET)
    submitted = st.form_submit_button("Triage Ticket", type="primary")

if submitted:
    if not body.strip():
        st.warning("Please enter the ticket body before submitting.")
    else:
        with st.spinner("Running the triage agent..."):
            try:
                response = requests.post(
                    API_URL,
                    json={"subject": subject, "body": body},
                    timeout=REQUEST_TIMEOUT,
                )
                response.raise_for_status()
                result = response.json()

            except requests.exceptions.ConnectionError:
                st.error(
                    "Could not reach the backend at http://localhost:8000. "
                    "Start it with: uvicorn backend.main:app --reload"
                )
                result = None

            except requests.exceptions.Timeout:
                st.error("The backend took too long to respond. Please try again.")
                result = None

            except requests.exceptions.HTTPError as exc:
                detail = ""
                try:
                    detail = exc.response.json().get("detail", "")
                except Exception:  # noqa: BLE001 - non-JSON error body
                    detail = exc.response.text
                st.error(f"Backend error ({exc.response.status_code}): {detail}")
                result = None

            except Exception as exc:  # noqa: BLE001 - anything else
                st.error(f"Unexpected error: {exc}")
                result = None

        if result:
            st.divider()
            st.subheader("Triage Result")

            col1, col2, col3 = st.columns(3)
            col1.metric("Category", result["category"])
            dot = PRIORITY_COLORS.get(result["priority"], "⚪")
            col2.metric("Priority", f"{dot} {result['priority']}")
            col3.metric("Routed To", result["team"])

            if result["needs_human"]:
                st.error(
                    "⚠️ **Escalated to a human agent.** This ticket was marked "
                    "Critical, so no automated reply was sent."
                )

            with st.expander("Agent reasoning", expanded=False):
                st.write(result["reasoning"])

            st.markdown("### Suggested Reply")
            st.info(result["suggested_response"])
