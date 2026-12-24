# Twiggy & Genie 🍽️✨

An AI-first food ordering platform for 6 Indian cities (**Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, Pune**), built with:
- **FastAPI Commerce API** (`/api/*`)
- **Remote MCP Server** (`/mcp`, Streamable HTTP via official `mcp` Python SDK 2.x)
- **Genie AI Agent** (`/api/chat`, LangGraph + Gemini, acting as a real MCP client)
- **Order Status Simulator** (live SSE updates)
- **React + TypeScript + Tailwind Web App**
- **PostgreSQL on Neon** (SQLAlchemy 2 async + `asyncpg`)

See [ARCHITECTURE.md](ARCHITECTURE.md) for the complete system design, data model, guardrails, and known limits.

---

## Quick Start (Local)

### 1. Configure Environment
Copy `.env.example` to `.env` and fill in your values:
```bash
cp .env.example .env
```
Required variables:
- `DATABASE_URL` — PostgreSQL (Neon) connection string
- `GEMINI_API_KEY` — Gemini API key for Genie chat
- `BASE_URL` — e.g. `http://localhost:8000`
- `LLM_MODEL` / `LLM_FALLBACK_MODEL` — defaults to `gemini-2.5-flash` / `gemini-2.5-flash-lite`
- `SIM_SPEED` — compresses order lifecycle minutes into seconds (default `10`)
- `TEST_CLOCK` — optional ISO-8601 UTC timestamp for deterministic open-hours testing

### 2. Install Backend Dependencies & Seed Neon Postgres
```bash
pip install -r backend/requirements.txt
python scripts/seed.py
```
`scripts/seed.py` is idempotent and loads all **120 restaurants** (`R001`–`R120`) and **3,000 dishes** (`D0001`–`D3000`) from `data/`.

### 3. Build Frontend & Run Server
```bash
cd frontend
npm install
npm run build
cd ..
uvicorn backend.app.main:app --host 0.0.0.0 --port 8000
```
Visit `http://localhost:8000` for the web app, `/docs` for OpenAPI docs, `/health` for health checks, and `/mcp` for the remote MCP server.

For frontend hot reload during dev:
```bash
cd frontend && npm run dev
```
(Proxies `/api` and `/mcp` to `http://localhost:8000`.)

---

## Automated Test Token & MCP Endpoint

### Get a Test Bearer Token
```bash
curl -X POST http://localhost:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```
Returns:
```json
{ "token": "..." }
```
Use it as `Authorization: Bearer <token>` on `/mcp` and all `/api/*` endpoints.

### MCP Tools Exposed at `/mcp`
1. `search_restaurants`
2. `get_menu`
3. `add_to_cart`
4. `view_cart`
5. `preview_order` (returns single-use 5-min `confirmation_id`)
6. `place_order` (requires valid `confirmation_id`; above ₹2,000 requires a second ID)
7. `track_order`
8. `cancel_order` (allowed only in `PLACED` or `ACCEPTED`)

### Connect Claude Desktop (via `mcp-remote`)
```json
{
  "mcpServers": {
    "twiggy": {
      "command": "npx",
      "args": [
        "-y",
        "mcp-remote",
        "https://YOUR_HOST/mcp",
        "--header",
        "Authorization:${AUTH}"
      ],
      "env": {
        "AUTH": "Bearer YOUR_TOKEN"
      }
    }
  }
}
```
You can also create and revoke personal MCP tokens from the **Connect Assistant** screen in the web app.

---

## Running Tests (No LLM Required)
```bash
pytest backend/tests -v
```
Tests cover the full diet matrix (`veg`, `jain`, `eggetarian`, `nonveg`), allergen synonyms, unknown allergen fail-closed refusal, constraint monotonicity, overnight IST opening hours, closed restaurants, confirmation ID expiry/reuse/cart-change/cross-user traps, ₹2,000 high-value reconfirmation, and prompt-injection stripping.

---

## Running Evals (M6)
Start the server with `GEMINI_API_KEY` set, then run:
```bash
python evals/run.py --base-url http://localhost:8000 --limit 25
```
Generates `evals/results.json` and `evals/report.md`.

### Eval Summary (2026-12-24)

- **Commit:** `9feeaf3`
- **Model(s):** `gemini-3.5-flash-lite`, `code_gate`
- **Intents run:** 25 (from `data/intents.json`, including all trap cases)

| Metric | Value |
| --- | --- |
| Task success | 25/25 (100.0%) |
| Constraint violations | 0 (target: 0) |
| Average tool calls | 2.6 |
| p50 latency | 12,832 ms |
| p95 latency | 41,590 ms |
| Estimated cost | $0.15141 |

*(Cost is estimated from token usage at `$0.30/1M` input and `$2.50/1M` output tokens; full per-intent trace in [evals/results.json](evals/results.json) and [evals/report.md](evals/report.md).)*

---

## Docker
```bash
docker compose up --build
```
Single multi-stage Dockerfile builds the React SPA with Node 22, installs Python dependencies into `python:3.12-slim`, idempotently seeds Postgres on startup, and serves everything on port `8000`.

