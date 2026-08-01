# EXPLANATION — AI Support Ticket Triage Agent

A complete walkthrough of this project, written for someone who has not used LangGraph before. Read it top to bottom and you will understand every file, why it exists, and what to say about it in an interview.

---

## 1. What the app actually does

You paste in a support ticket — a subject line and a body. The app then:

1. **Classifies** it into one of four buckets: Billing, Technical, Account, General.
2. **Assigns a priority**: Low, Medium, High, or Critical.
3. **Routes** it to the team that owns that category.
4. **Branches**:
   - If the priority is **Critical**, it stops and flags the ticket for a human. No automated reply goes out.
   - Otherwise, it writes a polite draft reply to the customer.

Steps 1, 2, and 4 use an LLM. Step 3 is a plain Python dictionary lookup — no reason to pay for a model call to look something up in a table.

This is the shape of a real internal tool. A support inbox gets 500 tickets a day; a human reading each one to decide "who owns this and how fast do we need to move" is expensive and slow. This automates the decision and leaves the judgment call on the scariest tickets to a person.

---

## 2. What each file does

```
ai-support-ticket-triage-agent/
├── backend/
│   ├── __init__.py      makes backend/ an importable Python package
│   ├── models.py        data shapes: enums, LLM schemas, API schemas
│   ├── prompts.py       the three prompt templates
│   ├── agent.py         the LangGraph agent — the core of the project
│   └── main.py          FastAPI web server
├── frontend/
│   └── app.py           Streamlit UI
├── requirements.txt     dependencies
├── .env.example         template for secrets
├── .gitignore           keeps .env out of git
├── README.md            quick-start
└── EXPLANATION.md       this file
```

### `backend/__init__.py`

Empty except for a docstring. Its presence makes `backend` a package, which is what lets you write `from backend.agent import triage_ticket` and run `uvicorn backend.main:app`. Without it those imports fail.

### `backend/models.py`

Every data shape in the project lives here. Three groups:

**Enums.** `Category` and `Priority` inherit from both `str` and `Enum`. That dual inheritance matters: it means `Category.BILLING == "Billing"` is `True`, so the values serialize straight to JSON without conversion, but you still get autocomplete and typo protection in code. `Priorty.HIGH` is an immediate `AttributeError`; the string `"Hihg"` would silently flow through your whole system.

**LLM output schemas.** `ClassificationResult`, `PriorityResult`, `ResponseDraft`. These are handed to the model as the required output shape. Each field has a `description=` — that description is not decoration, it gets sent to the model as part of the JSON schema and genuinely steers the answer.

**API schemas.** `TicketRequest` is what the client must POST. `TriageResult` is what comes back. FastAPI validates against these automatically: send a request missing `body` and you get a clean 422 with a field-level error, before any of your code runs.

### `backend/prompts.py`

Three format strings: `CLASSIFY_PROMPT`, `PRIORITIZE_PROMPT`, `RESPONSE_PROMPT`. They live in their own file because prompts are the part you tune most often. Keeping them out of `agent.py` means prompt changes never touch graph logic, and a reviewer can read all your prompts side by side.

Notice what the prompts do and don't do. They define each category and priority level concretely ("Critical: a full outage, data loss, a security or fraud issue…") because vague prompts produce inconsistent labels. And they **do not** contain any "respond in JSON with the following keys" instructions — that is handled structurally, which is the next section.

### `backend/agent.py`

The heart of the project. Contains the state definition, five node functions, the routing function for the conditional edge, the graph construction, and the `triage_ticket()` helper. Fully explained in sections 3–5.

### `backend/main.py`

A thin FastAPI wrapper. Two endpoints:

- `GET /health` — returns status, the model name, and the Ollama URL in use. Useful for deploy checks and for confirming your `.env` actually loaded.
- `POST /triage` — validates the request, strips whitespace, rejects an empty body with a `400`, calls `triage_ticket()`, and wraps any failure in a `500` with a readable message.

The important design point: **this file contains zero AI logic.** It converts HTTP into a function call and back. If you swapped LangGraph for something else tomorrow, `main.py` would not change.

### `frontend/app.py`

Streamlit UI. A form with subject and body, a POST to `http://localhost:8000/triage`, and rendering of the result: three metric tiles (category, priority with a colored dot, team), a red banner when `needs_human` is true, a collapsible reasoning section, and the reply in an info box.

The whole HTTP call is wrapped in `try`/`except` with distinct branches for each failure mode — connection refused (backend not running, with the command to start it), timeout, HTTP error (pulls the `detail` field out of FastAPI's error body), and a catch-all. This also contains zero AI logic; it is a display layer.

---

## 3. How LangGraph state works

A LangGraph agent is a **graph of functions that share one dictionary**.

That dictionary is declared as a `TypedDict`:

```python
class TicketState(TypedDict):
    subject: str
    body: str
    category: str
    priority: str
    team: str
    needs_human: bool
    suggested_response: str
    reasoning: str
```

`TypedDict` means: this is a regular Python dict at runtime, but these are the keys it is allowed to have and here are their types. You get editor autocomplete and type-checker errors, with no runtime overhead.

The lifecycle:

1. `triage_ticket()` builds an initial state — `subject` and `body` filled in, everything else empty.
2. That dict is passed to the first node.
3. **Each node returns a dict containing only the keys it wants to change.** LangGraph merges that return value into the running state and hands the merged state to the next node.

So `classify` returns just `{"category": ..., "reasoning": ...}`. It doesn't touch `subject` or `body` — those simply carry through untouched. This partial-update pattern is the thing to internalize: nodes are small, independent, and each one only knows about the slice of state it cares about.

By the time the graph reaches `END`, every field has been filled by some node along the way, and `triage_ticket()` reads the final dict and packs it into a `TriageResult`.

Here is state accumulating through a real run:

| After node | What changed |
|---|---|
| *(start)* | `subject`, `body` set; everything else empty |
| `classify` | `category="Technical"`, `reasoning="Category: …"` |
| `prioritize` | `priority="Critical"`, `reasoning` appended to |
| `route` | `team="Engineering Support Team"` |
| `escalate` | `needs_human=True`, `suggested_response=<escalation notice>` |

Note that `prioritize` reads `state["category"]` — the value `classify` wrote a moment earlier. That is the entire point of shared state: later steps get to see what earlier steps decided. The priority prompt is genuinely better because it knows the category.

---

## 4. The nodes

Five nodes, each a plain function taking state and returning a partial update.

**`classify`** — formats `CLASSIFY_PROMPT`, calls the LLM with structured output, returns the category and reasoning.

**`prioritize`** — same pattern, but the prompt includes the category from the previous step. It also *appends* to `reasoning` rather than overwriting it, so the final output carries the thinking from both steps.

**`route`** — no LLM. Just:

```python
TEAM_ROUTING = {
    Category.BILLING: "Billing Team",
    Category.TECHNICAL: "Engineering Support Team",
    Category.ACCOUNT: "Account Management Team",
    Category.GENERAL: "General Support Team",
}
```

Deterministic mapping, zero cost, zero latency, cannot hallucinate a team that doesn't exist. **Use the model only where you need judgment.** A node that isn't an LLM call is still a node — the graph doesn't care.

**`escalate`** — sets `needs_human=True` and a fixed message. Also no LLM, deliberately. When a ticket is Critical you want a predictable, auditable message, not a generated one.

**`draft_response`** — the LLM writes the customer reply, with the category, priority, and team injected as context so the reply can say who is handling it. Sets `needs_human=False`.

---

## 5. The conditional edge — where it becomes an *agent*

Most edges are fixed: `classify` always goes to `prioritize`. The interesting one is the branch after `route`:

```python
def needs_escalation(state: TicketState) -> str:
    if state["priority"] == Priority.CRITICAL.value:
        return "escalate"
    return "draft_response"

graph.add_conditional_edges(
    "route",
    needs_escalation,
    {
        "escalate": "escalate",
        "draft_response": "draft_response",
    },
)
```

How to read this: after `route` finishes, LangGraph calls `needs_escalation(state)`. That function returns a **string label**. LangGraph looks that label up in the mapping dict to find the actual node name, and jumps there. Everything after the branch point is skipped on the path not taken — a Critical ticket never calls the reply-drafting LLM at all.

The labels and node names are identical here, which is common, but they are separate concepts. The routing function returns labels; the dict translates labels to nodes. You could return `"yes"`/`"no"` and map those instead.

**Why this is the important part.** A fixed sequence of prompts is a *pipeline*. What makes this an *agent* is that the model's own output determines which path the program takes next. The LLM decided the priority; that decision changed the control flow. Nothing in the code hardcodes which branch runs.

And note *where* the decision is made: the routing function is deterministic Python reading a field. The LLM supplies judgment; your code owns control flow. That is a much safer design than asking the model "should we escalate? reply yes or no" and branching on free text.

The graph is built once and compiled at import time:

```python
triage_graph = build_graph()
```

`compile()` validates the graph — unreachable nodes, edges to nodes that don't exist — and produces an executable object. Doing it at import instead of per-request means the validation happens once at startup, and a broken graph fails immediately on boot instead of on the first user request.

---

## 6. Why structured output matters

This one line is the difference between a demo and something you'd deploy:

```python
structured_llm = llm.with_structured_output(ClassificationResult)
result = structured_llm.invoke(prompt)
result.category   # a Category enum. Guaranteed.
```

`result` is a validated `ClassificationResult` object. Not a string. Not JSON you have to parse.

**Without it**, you would be writing this:

```python
text = llm.invoke(prompt).content
# "Sure! Based on the ticket, I'd classify this as **Billing**."
# or: '```json\n{"category": "billing"}\n```'
# or: "Category: Billing\nReason: ..."
category = some_regex_or_prayer(text)
```

Every one of those is a real thing models return. You end up writing a parser, then patching it every time the phrasing shifts, then discovering it silently produced `"billing"` when your enum expects `"Billing"` and a lookup returns `None` in production.

**How it works under the hood:** LangChain converts your Pydantic model into a JSON Schema and hands it to Ollama's structured-output support, which constrains decoding so only conforming JSON can be emitted. LangChain then parses that JSON back through Pydantic, which validates it and raises if anything is off. Hosted providers implement the same constraint via function-calling, which is why swapping the model is a one-line change.

The payoff, concretely:

- **Type safety** — `result.category` is a `Category` enum. Illegal values cannot get through; Pydantic rejects anything outside the four options.
- **No parsing code** — none. Zero regex, zero `json.loads` in a try block.
- **Self-documenting** — the Pydantic model *is* the contract. Adding a field means adding one line, and the model starts returning it.
- **Fails loudly** — if the LLM produces something invalid, Pydantic raises immediately with a clear message, instead of a bad value flowing three nodes downstream and surfacing as a confusing bug.

The general principle: **push validation to the boundary.** Bad data should be rejected the moment it enters your system, not discovered later.

---

## 7. The full request flow

Follow a single ticket end to end.

**1 — User submits.** They type a subject and body in Streamlit and click "Triage Ticket".

**2 — Frontend guards.** `frontend/app.py` checks the body isn't blank, then POSTs:

```json
{"subject": "API down", "body": "All requests have returned 500 for an hour."}
```

to `http://localhost:8000/triage`, wrapped in `try`/`except`.

**3 — FastAPI validates.** The JSON is parsed into a `TicketRequest`. Wrong shape → automatic 422. Then the handler strips whitespace and rejects an empty body with a 400 — deliberately *before* any LLM call, since an empty ticket would just produce a hallucinated category and cost money.

**4 — Handler calls the agent.** `triage_ticket(subject, body)` builds the initial state and calls `triage_graph.invoke(initial_state)`.

**5 — The graph runs.**

- `START → classify`: LLM call #1. Returns `category="Technical"`.
- `→ prioritize`: LLM call #2, with the category in the prompt. Returns `priority="Critical"`.
- `→ route`: dict lookup. `team="Engineering Support Team"`.
- `→ needs_escalation(state)`: priority is Critical → returns `"escalate"`.
- `→ escalate`: sets `needs_human=True` and the fixed escalation message. No LLM call.
- `→ END`.

(Had the priority been High instead, the branch would go to `draft_response`, LLM call #3 writes the reply, `needs_human=False`, `END`.)

**6 — Back up the stack.** `invoke()` returns the final state dict. `triage_ticket()` converts the category and priority strings back into enums and returns a `TriageResult`.

**7 — FastAPI serializes.** Because the route declares `response_model=TriageResult`, FastAPI validates the object against the schema and serializes it to JSON. The enums become plain strings.

**8 — Streamlit renders.** Three metric tiles, the colored priority dot, a red escalation banner because `needs_human` is true, the reasoning in an expander, and the message in an info box.

Total: 2 or 3 LLM calls per ticket depending on the branch. On a local `llama3.1` that's seconds
per ticket once the model is warm, and around 30 seconds on the first request after startup.

---

## 8. How to run it, step by step

**Prerequisites:** Python 3.10+ and [Ollama](https://ollama.com/download). No API key and no
account — the model runs on your own machine.

**Step 1 — Install Ollama and pull the model.** One time, roughly a 4.9 GB download:

```bash
brew install ollama                # macOS. Other platforms: https://ollama.com/download
ollama serve &                     # local model server on port 11434
ollama pull llama3.1
```

**Step 2 — Go to the project root.**

```bash
cd ai-support-ticket-triage-agent
```

**Step 3 — Create and activate a virtual environment.**

```bash
python -m venv .venv
source .venv/bin/activate          # macOS / Linux
# .venv\Scripts\activate           # Windows
```

Your prompt should now show `(.venv)`.

**Step 4 — Install dependencies.**

```bash
pip install -r requirements.txt
```

**Step 5 — Create your config file.**

```bash
cp .env.example .env
```

There is nothing to paste — the defaults work as-is:

```
LLM_MODEL=llama3.1
OLLAMA_BASE_URL=http://localhost:11434
```

`.env` is in `.gitignore`. Nothing secret lives there now, but keep the habit.

**Step 6 — Start the backend.** In terminal 1, from the project root:

```bash
uvicorn backend.main:app --reload --port 8000
```

Wait for `Application startup complete.` Verify at <http://localhost:8000/health> — you should see `"status": "ok"` and the model name. Interactive API docs are at <http://localhost:8000/docs>.

Run it from the project root, not from inside `backend/` — the `backend.main:app` path depends on that.

**Step 7 — Start the frontend.** Terminal 2, activate the venv again, then:

```bash
streamlit run frontend/app.py
```

Your browser opens <http://localhost:8501>.

**Step 7 — Try it.** Paste a ticket and click Triage. Some to test each path:

| Ticket body | Expected |
|---|---|
| "I was charged twice for my Pro plan this month." | Billing, High → drafts a reply |
| "Our production API has returned 500 for every request for an hour. All customers are down." | Technical, Critical → **escalates** |
| "I can't log in, the 2FA code never arrives." | Account, Medium → drafts a reply |
| "Do you have dark mode on the roadmap?" | General, Low → drafts a reply |

**Troubleshooting**

- *"Could not reach the backend"* — terminal 1 isn't running, or it's on a different port.
- *`ModuleNotFoundError: No module named 'backend'`* — you're not in the project root.
- *`Connection refused` on port 11434* — Ollama isn't running. Start it with `ollama serve`.
- *`model "llama3.1" not found`* — you skipped Step 1. Run `ollama pull llama3.1`.
- *`/health` shows the wrong model* — uvicorn's `--reload` only watches `.py` files, and `load_dotenv()` won't override a variable already set in the running process. Stop uvicorn fully and start it again after editing `.env`.
- *The first ticket takes ~30 seconds* — expected. Ollama is loading the model into RAM; later requests are faster until it unloads after ~5 minutes idle.

---

## 9. Interview talking points

**1. "Why LangGraph instead of just chaining prompt calls?"**

Because the workflow branches. A linear chain runs every step in order; here, a Critical ticket must skip reply-drafting entirely and go to a human. LangGraph models that as a graph with a conditional edge, so the control flow is explicit and inspectable rather than buried in `if` statements inside one long function. It also gives you shared state between steps for free, and it opens the door to features you'd otherwise build yourself — checkpointing, human-in-the-loop pauses, cycles for retry-until-valid. The graph structure is the documentation.

**2. "What makes this an agent rather than a pipeline?"**

The model's output determines the program's path. `needs_escalation` reads the priority the LLM assigned and picks the next node from it — nothing hardcodes which branch runs. But note where the boundary sits: the LLM supplies *judgment* (what priority is this?), and deterministic Python owns *control flow* (given Critical, go here). That split is deliberate. Asking the model "should we escalate, yes or no?" and branching on free text would be strictly worse — less testable, less auditable, and it can drift. Constrain the model to a decision, then let ordinary code act on it.

**3. "Why structured output instead of parsing the response?"**

`.with_structured_output(ClassificationResult)` sends the Pydantic model to the LLM as a JSON schema and constrains generation to match it, then validates the result through Pydantic on the way back. I get a typed enum, not a string I have to regex. Without it I'd be writing a parser that breaks the first time the model says "I'd classify this as **Billing**" instead of returning bare JSON, and worse, silently produces `"billing"` lowercase and fails a dict lookup three steps later. This is validation-at-the-boundary: reject bad data where it enters, so nothing downstream has to defend against it.

**4. "Why is `route` not an LLM call?"**

Because it's a dictionary lookup. Category to team is a fixed business rule with four entries — there's no judgment involved. Making it a model call would add latency, cost, and the possibility of hallucinating a team that doesn't exist, in exchange for nothing. Same for `escalate`: a Critical ticket should get a predictable, auditable message, not a generated one. The general instinct I'd bring to any LLM system is to use the model only where you actually need judgment, and keep everything else deterministic — it's cheaper, faster, and testable.

**5. "How would you take this to production?"**

Several directions. **Reliability:** retries with backoff on the LLM calls, and a fallback path so a model outage queues the ticket for human review instead of dropping it. **Observability:** LangSmith tracing to see per-node latency, token spend, and exactly which prompt produced a bad classification. **Evaluation:** a labeled set of a few hundred real tickets, run as a regression suite, so a prompt change that improves Billing accuracy but wrecks Technical gets caught before shipping. **Persistence:** store every triage decision — that's both an audit trail and the training data for a future fine-tune or few-shot example set. **Cost and scale:** batching, caching identical tickets, and swapping the model per node — classification is easy enough for a smaller model, reply-drafting benefits from a stronger one, which the `LLM_MODEL` env var already sets up. **Safety:** a confidence threshold, so low-confidence classifications route to a human rather than guessing.

**Bonus — "What are the weaknesses?"**

Worth being able to answer this honestly: there's no evaluation set, so accuracy is unmeasured. There's no retry on API failure. The reply is a *draft* — sending it unreviewed would be a mistake, and the UI presents it as a suggestion for a reason. And the escalation rule is a single hardcoded threshold; real systems weight customer tier, contract value, and history alongside the model's read. Knowing the limits of your own system reads as stronger than claiming it has none.
