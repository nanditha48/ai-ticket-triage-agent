# AI Support Ticket Triage Agent

An agentic workflow that takes a customer support ticket and, in one pass:

1. **Classifies** it as Billing, Technical, Account, or General
2. **Assigns a priority** of Low, Medium, High, or Critical
3. **Routes** it to the owning team
4. **Drafts a polite reply** — or, if the ticket is Critical, **escalates it to a human**

Built with LangGraph + LangChain, served by FastAPI, with a Streamlit UI. The model runs
locally through [Ollama](https://ollama.com) (`llama3.1`) — no API key and no per-request cost.

---

## Architecture

```
Streamlit UI  ──HTTP POST──▶  FastAPI  ──▶  LangGraph agent  ──▶  Ollama
(frontend/)                  (backend/main.py)  (backend/agent.py)   (localhost:11434)
```

The graph:

```
START ─▶ classify ─▶ prioritize ─▶ route ─┬─ Critical ─▶ escalate ───────▶ END
                                          └─ otherwise ▶ draft_response ─▶ END
```

## Project structure

| Path | Purpose |
|------|---------|
| `backend/models.py` | Enums, LLM output schemas, API request/response schemas |
| `backend/prompts.py` | The three prompt templates |
| `backend/agent.py` | LangGraph `StateGraph`, nodes, conditional edge, `triage_ticket()` |
| `backend/main.py` | FastAPI app: `GET /health`, `POST /triage` |
| `frontend/app.py` | Streamlit UI that calls the backend |
| `requirements.txt` | Dependencies |
| `.env.example` | Template for `LLM_MODEL` and `OLLAMA_BASE_URL` |
| `EXPLANATION.md` | Full beginner walkthrough + interview talking points |

## Setup

**1. Install Ollama and pull the model** (one time, ~4.9 GB download):

```bash
brew install ollama                 # macOS. Linux/Windows: https://ollama.com/download
ollama serve &                      # start the local model server
ollama pull llama3.1
```

**2. Install the Python dependencies:**

```bash
cd ai-support-ticket-triage-agent

python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

pip install -r requirements.txt

cp .env.example .env             # no key to paste - defaults work as-is
```

## Run

Three processes, all from the project root. The two Python ones need the virtualenv active.

**Terminal 1 — Ollama** (skip if `ollama serve` is already running, or if you ran
`brew services start ollama` to keep it running at login):

```bash
ollama serve
```

Check it: <http://localhost:11434> — should say `Ollama is running`.

**Terminal 2 — backend:**

```bash
uvicorn backend.main:app --reload --port 8000
```

Check it: <http://localhost:8000/health> · Docs: <http://localhost:8000/docs>

**Terminal 3 — frontend:**

```bash
streamlit run frontend/app.py
```

Opens at <http://localhost:8501>.

> The first ticket after startup takes ~30 s while the model loads into RAM; later ones are
> faster. The model unloads after ~5 minutes idle, so the next request pays that cost again.

## Try it from the command line

```bash
curl -X POST http://localhost:8000/triage \
  -H "Content-Type: application/json" \
  -d '{"subject":"Charged twice","body":"I was billed $299 twice this month. Please refund the duplicate."}'
```

## Sample tickets

Labels below are what `llama3.1` actually returned on a local run — the category is stable,
but priority is a judgement call and can shift between runs or models.

| Ticket body | Category | Priority | Branch |
|---|---|---|---|
| "I was charged twice for my Pro plan this month." | Billing | Medium | drafts a reply |
| "Our production API has returned 500 for every request for the last hour. All our customers are down." | Technical | Critical | **escalates** |
| "I can't log in, the 2FA code never arrives by SMS." | Account | Medium | drafts a reply |
| "Do you have a dark mode on the roadmap?" | General | Low | drafts a reply |

## Configuration

Both settings live in `.env` and are read at startup:

| Variable | Default | Purpose |
|----------|---------|---------|
| `LLM_MODEL` | `llama3.1` | Any model you've pulled with `ollama pull` |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Point at a remote Ollama host if not local |

Changing `.env` requires a **full backend restart** — `--reload` only watches `.py` files, and
`load_dotenv()` will not override a variable already set in the running process.

## Troubleshooting

| Symptom | Cause and fix |
|---------|---------------|
| `Connection refused` on port 11434 | Ollama isn't running — start `ollama serve` |
| `model "llama3.1" not found` | Run `ollama pull llama3.1` |
| Backend still reports an old model | Restart uvicorn; see the note above |
| Frontend shows a connection error | Backend isn't up — start it before Streamlit |

## Notes

- `temperature=0` keeps triage decisions consistent for the same input.
- The graph is compiled once at import, so requests reuse the same compiled object.
- An empty ticket body returns `400` rather than calling the LLM.
- `llama3.1` is an 8B model — it handles clear-cut tickets well, but its `reasoning` text is
  unreliable on ambiguous ones and can cite justifications not present in the ticket. Swapping in
  a hosted model is a two-line change in `backend/agent.py` plus the matching package.
  
<img width="1464" height="767" alt="Screenshot 2026-08-01 at 8 42 32 PM" src="https://github.com/user-attachments/assets/c09ef8d7-f436-43f7-bc63-4395247f219d" />



<img width="1463" height="811" alt="Screenshot 2026-08-01 at 8 43 57 PM" src="https://github.com/user-attachments/assets/efd64159-1fa6-4ee0-9d1f-69e49ca02ce3" />



See `EXPLANATION.md` for a line-by-line explanation of how it all works.
