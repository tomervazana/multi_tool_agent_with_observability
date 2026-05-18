# Multi-Tool Agent with Observability

A REST API around a general-purpose AI agent that solves multi-step tasks by reasoning step-by-step and calling external tools. Every reasoning step, tool call, and result is captured in a structured trace and persisted to SQLite so any past task can be replayed.

LLM: **Google Gemini** (`gemini-2.5-flash` by default) via the free tier of Google AI Studio — no paid API keys required.

---

## Architecture

```
                     ┌─────────────────────────────────────────────────┐
                     │                  FastAPI app                    │
  client ───────────►│  POST /task   GET /tasks/{id}   GET /health     │
   (curl / UI)       │                       │                         │
                     │                       ▼                         │
                     │             ┌──────────────────┐                │
                     │             │  reasoning loop  │  ◄──── trace   │
                     │             │   (app/agent)    │       steps    │
                     │             └────────┬─────────┘         │      │
                     │                      │ tool calls        │      │
                     │                      ▼                   │      │
                     │   ┌─────────┐  ┌──────────────┐          │      │
                     │   │ Gemini  │  │ tool registry│          │      │
                     │   │   API   │  │  • calc      │          │      │
                     │   └─────────┘  │  • weather   │          │      │
                     │                │  • web_search│          │      │
                     │                │  • units     │          │      │
                     │                │  • db_query  │          ▼      │
                     │                └──────────────┘     ┌─────────┐ │
                     │                                     │ SQLite  │ │
                     │                                     │  store  │ │
                     │                                     └─────────┘ │
                     └─────────────────────────────────────────────────┘
```

**Components**
- `app/main.py` — FastAPI routes; constructs the `Store`, LLM provider, and tool registry once at startup.
- `app/agent/loop.py` — the reasoning loop (≈120 lines, no framework).
- `app/agent/llm.py` — `LLMProvider` protocol with two implementations: `GeminiLLM` (real) and `FakeLLM` (scripted, used by tests).
- `app/tools/` — five real tool implementations (no mocks). Each tool exposes `NAME`, `DESCRIPTION`, `SCHEMA`, and a `run()` function; `registry.py` exposes them to the loop.
- `app/observability/store.py` + `schema.sql` — SQLite persistence for `tasks`, `trace_steps`, `conversations`, plus the seeded `products` / `orders` catalog used by `database_query`.

---

## Setup & run

### 1. Get a free Gemini API key
Go to https://aistudio.google.com/apikey and create a key. The free tier is more than enough for the example tasks.

### 2. Configure
```bash
cp .env.example .env
# edit .env and paste your key into GEMINI_API_KEY=
```

### 3. Run with Docker (recommended)
```bash
docker compose up --build
```
The service comes up at **http://localhost:8000**. The UI lives at **http://localhost:8000/**, OpenAPI docs at **http://localhost:8000/docs**.

### 4. Run without Docker (local dev)
```bash
python -m venv .venv
.venv/Scripts/activate           # Windows
source .venv/bin/activate        # macOS/Linux
pip install -r requirements.txt
uvicorn app.main:app --reload
```

### 5. Run tests (no API key needed)
Tests use a scripted `FakeLLM` and run fully offline:
```bash
LLM_PROVIDER=fake pytest -v
```

---

## Reasoning-loop design

The loop is hand-rolled on top of Gemini's native function-calling. No agent framework. Pseudocode:

```
messages = [system_prompt] + prior_conversation + [user_task]

for _ in range(MAX_ITERS):
    response = llm.chat(messages, tools=tool_specs)
    if response.text:
        trace.append({kind: thought or final, content: response.text, tokens, latency})

    messages.append(assistant_message(response))

    if not response.tool_calls:
        final_answer = response.text
        break

    for call in response.tool_calls:
        trace.append({kind: tool_call, tool: name, input: args})
        output = tool_registry[name].fn(**args)
        trace.append({kind: tool_result, tool: name, output, latency})
        messages.append(tool_message(output))
else:
    trace.append({kind: error, content: "max iterations exceeded"})

store.save_task(task_id, trace, latency, tokens)
```

Per spec, **tool outputs are never returned verbatim as the final answer**. The system prompt requires the model to synthesize a natural-language answer after the last tool call, and that synthesis is the only thing emitted as `final_answer`.

**What gets persisted per task**
- `tasks` row: input, final_answer, started_at, finished_at, total_latency_ms, prompt_tokens, completion_tokens, error
- `trace_steps` rows: one per `thought`, `tool_call`, `tool_result`, `final`, or `error` event — with tool I/O JSON, per-step latency, and per-call token usage

All steps are written in a single transaction at task completion so partial traces never appear in the store.

---

## API reference

| Method + Path | Description |
|---|---|
| `POST /task` | Submit a task. Body: `{ "task": "...", "conversation_id": "uuid-or-null" }`. Returns `task_id`, `conversation_id`, `final_answer`, `trace[]`, `latency_ms`, `token_usage`. |
| `GET /tasks/{task_id}` | Fetch a stored task and its trace. |
| `GET /health` | `{ status, llm_reachable, model, provider }`. Pings Gemini once a minute. |

Open `http://localhost:8000/docs` for the auto-generated OpenAPI spec.

---

## Tools

| Tool | What it does |
|---|---|
| `calculator` | Safe expression eval via `asteval` (no `eval`). |
| `weather` | Open-Meteo (free, no key) for current weather; geocodes the city first. |
| `web_search` | DuckDuckGo via `duckduckgo-search` (no key). |
| `unit_converter` | `pint` library. Handles length, weight, temperature, time, volume, speed, plus currency with static reference rates. |
| `database_query` | Read-only SQL against a seeded SQLite catalog (`products`, `orders`). Only SELECT/WITH is accepted; writes and multi-statement input are rejected. |

---

## Example tasks

> All curl examples assume the server is running at `localhost:8000`. Traces below are abbreviated for readability — the full trace appears in every response.

### Example 1 — Calculator
```bash
curl -X POST http://localhost:8000/task -H 'Content-Type: application/json' \
  -d '{"task":"What is 17% of (250 + 80)?"}'
```
**Expected final answer:** *"17% of 330 is 56.1."*
**Trace shape:**
```
thought      → "I'll compute this with the calculator."
tool_call    → calculator { expression: "0.17 * (250 + 80)" }
tool_result  → { value: 56.1 }
final        → "17% of 330 is 56.1."
```

### Example 2 — Weather comparison (two tool calls)
```bash
curl -X POST http://localhost:8000/task -H 'Content-Type: application/json' \
  -d '{"task":"Is it warmer in Tel Aviv or Berlin right now?"}'
```
**Expected final answer:** *"Tel Aviv is warmer right now (22.3 °C vs Berlin's 14.5 °C)."*
**Trace shape:**
```
thought      → "I need current temperatures for both cities."
tool_call    → weather { city: "Tel Aviv" }
tool_result  → { temperature_c: 22.3, conditions: "clear sky", ... }
tool_call    → weather { city: "Berlin" }
tool_result  → { temperature_c: 14.5, conditions: "overcast", ... }
final        → "Tel Aviv is warmer right now (22.3 °C vs Berlin's 14.5 °C)."
```

### Example 3 — Web search
```bash
curl -X POST http://localhost:8000/task -H 'Content-Type: application/json' \
  -d '{"task":"Who won the most recent Formula 1 Monaco Grand Prix?"}'
```
**Expected final answer:** a one-sentence summary that names the winner, drawn from the top web result.
**Trace shape:**
```
thought      → "I'll search the web for the most recent Monaco GP result."
tool_call    → web_search { query: "most recent Monaco Grand Prix winner" }
tool_result  → { results: [{title, url, snippet}, ...] }
final        → "<driver> won the most recent Monaco Grand Prix."
```

### Example 4 — Unit conversion
```bash
curl -X POST http://localhost:8000/task -H 'Content-Type: application/json' \
  -d '{"task":"How many ounces are in 2.5 kilograms?"}'
```
**Expected final answer:** *"2.5 kg is about 88.18 oz."*
**Trace shape:**
```
thought      → "I'll convert kilograms to ounces."
tool_call    → unit_converter { value: 2.5, from_unit: "kg", to_unit: "oz" }
tool_result  → { value: 88.1849, unit: "ounce", ... }
final        → "2.5 kg is about 88.18 oz."
```

### Example 5 — Database query
```bash
curl -X POST http://localhost:8000/task -H 'Content-Type: application/json' \
  -d '{"task":"Which product has the most orders, and how many?"}'
```
**Expected final answer:** *"Aurora Wireless Headphones has the most orders (7)."*
**Trace shape:**
```
thought      → "I'll query the orders table grouped by product."
tool_call    → database_query { sql: "SELECT p.name, COUNT(*) AS n FROM orders o JOIN products p ON p.id = o.product_id GROUP BY p.id ORDER BY n DESC LIMIT 1" }
tool_result  → { rows: [{ name: "Aurora Wireless Headphones", n: 7 }] }
final        → "Aurora Wireless Headphones has the most orders (7)."
```

### Multi-turn follow-up
Pass the `conversation_id` from a previous response and the agent will see the prior turn:
```bash
# First call returns conversation_id "abc-123"
curl -X POST http://localhost:8000/task -H 'Content-Type: application/json' \
  -d '{"task":"What did I just ask you?","conversation_id":"abc-123"}'
```

### Retrieving a past task
```bash
curl http://localhost:8000/tasks/<task_id>
```
Returns the same payload as the original `POST /task` response — useful for replaying traces from the persistent store.

---

## Assumptions & limitations

- **Gemini free tier** has per-minute and per-day request caps. Heavy concurrent use will hit them; the API will surface a 429 from Gemini in the trace.
- **DuckDuckGo** rate-limits anonymous scraping. If `web_search` returns nothing, retry after a few seconds.
- **Currency conversion** uses static reference rates baked into the unit_converter — not live FX. This is documented in the tool's output payload via the `note` field.
- **`database_query`** is intentionally restricted to read-only SELECT/WITH statements; writes and DDL are rejected before the SQL ever reaches SQLite.
- The reasoning loop bounds iterations via `MAX_ITERS` (default 8). If the LLM keeps requesting tool calls past this, the loop returns a structured error in the trace rather than running forever.

## Project layout

```
app/
  main.py                  FastAPI routes
  config.py                env settings
  agent/
    loop.py                reasoning loop
    llm.py                 LLMProvider + GeminiLLM + FakeLLM
    prompts.py             system prompt
    schemas.py             Pydantic request/response models
  tools/
    registry.py            name -> {description, schema, fn}
    calculator.py
    weather.py
    web_search.py
    unit_converter.py
    database_query.py
  observability/
    store.py               SQLite persistence
    schema.sql             DDL
  seed/
    catalog_data.py        seed rows for products + orders
static/
  index.html               minimal UI
tests/
  test_tools.py            per-tool unit tests
  test_loop.py             scripted FakeLLM end-to-end
  test_api.py              FastAPI TestClient round trips
Dockerfile
docker-compose.yml
requirements.txt
.env.example
```
