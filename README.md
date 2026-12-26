# Twiggy & Genie 🍽️✨

An AI-first food ordering platform for 6 Indian cities (**Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, Pune**), built with:
- **FastAPI Commerce API** (`/api/*`)
- **Remote MCP Server** (`/mcp`, Streamable HTTP via official `mcp` Python SDK 2.x)
- **Genie AI Agent** (`/api/chat`, LangGraph + Gemini, acting as a real MCP client)
- **Order Status Simulator** (live SSE updates)
- **React + TypeScript + Tailwind Web App**
- **PostgreSQL on Neon** (SQLAlchemy 2 async + `asyncpg`)

See [ARCHITECTURE.md](ARCHITECTURE.md) for the complete system design, data model, guardrails, and known limits.

### ✨ Highlights & Bonus Features Implemented
- **🎤 Voice Ordering (Speech-In & Speech-Out):** Speak orders directly into Genie Chat (`SpeechRecognition` with live interim text, toggle-to-stop, inline error hints) and listen to replies & order updates aloud (`speechSynthesis` toggle with `en-IN → en-* → default` fallback and per-message replay).
- **🇮🇳 Hinglish Ordering & Confirmations:** Understands Hinglish chat and confirms orders on `"haan"`, `"order kar do"`, `"kardo"`, `"hanji"` — while rejecting modified replies like `"yes but make it two"`.
- **👥 Group Orders via Shared Link:** Hosts create a shareable `/group/{share_token}` link (no login needed for friends), host diet/allergen guardrails block unsafe guest additions automatically, and merging uses an atomic SQL claim + `mode="set"` to prevent double-merge bugs.
- **🍽️ Multi-Restaurant Carts (with Warning):** Warns before combining dishes from different restaurants, then lets users append (`confirm_multi_restaurant=True`) or replace atomically (`replace_cart=True`).
- **📡 Live Order Tracking in Chat (G3) + Preference Memory (G2) + Streaming Tool Trace (G1):** Real-time SSE status cards (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`) with `Last-Event-ID`/`since_id` reconnect replay, past-order memory (`"your usual"`), and collapsible tool-call rows.
- **⚡ Persistent MCP Session Reuse:** One Streamable HTTP MCP session per chat turn (**2.22× faster** — 5 calls dropped from `8,120 ms` to `3,654 ms`).

---

## 📖 How to Use the App

### 1. Sign Up & Safety Profile
- Open the app and click **Create account** (choose your **diet**: Vegetarian / Jain / Eggetarian / Non-veg, **city**, **delivery address**, **default budget**, and **allergens** to block).
- Update these anytime from the **Profile** tab. Saved diet and allergen rules can **never** be relaxed in chat or by restaurant descriptions.

### 2. Order with Genie Chat (English or Hinglish)
- Type or speak a request in **Genie Chat**, e.g.:
  - *"order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian"*
  - *"make it two"* / *"swap the paneer for something less spicy"*
  - *"what is my usual order?"* (uses your past non-cancelled orders)
- Expand any **tool-call row** to inspect arguments, latency, and exact results.
- Watch the **Live Cart** panel update in real time along with active guardrail chips (`Veg`, `No peanut`, `Under ₹300`).
- When ready, Genie shows an **Order Preview** card. Reply **`yes`**, **`confirm`**, **`haan`**, or **`order kar do`** (or click **Confirm & Place Order**). Orders above **₹2,000** require a **second explicit confirmation**.
- Chat history and pending previews persist in Postgres across tab switches and page refreshes.

### 3. Multi-Restaurant Carts
- Adding a dish from a second restaurant triggers a **`DIFFERENT_RESTAURANT`** warning first.
- Confirm to **keep existing items and append** (`confirm_multi_restaurant=True`), or ask to clear and switch (`replace_cart=True`). Both restaurants' opening hours and ETAs are checked automatically.

### 4. Voice Ordering (Speech-In & Speech-Out)
- **Speech-In:** Click the **microphone button** next to the chat input *(Chrome or Edge over HTTPS / `localhost`, mic permission allowed)*. Words appear live as you speak; click again to stop. Any mic/browser error shows clearly in a banner.
- **Speech-Out:** Click **Voice Off / Voice On** in the chat header to have Genie read replies and live order-status updates aloud automatically (or click the small speaker icon on any assistant message to replay it).

### 5. Group Orders (Shared Link — No Login for Friends)
1. Go to the **Groups** tab, enter a title (e.g., *Team Lunch*), and click **Create link**.
2. Click **Copy link** and share `/group/{share_token}` with friends.
3. Friends open the link **without logging in**, enter their name, search open dishes in your city, and add items. Host diet & allergen guardrails are automatically enforced on every guest addition.
4. Watch items and per-person subtotals auto-refresh live, then click **Merge into Cart** (atomic, exact quantities via `mode="set"`). Genie Chat opens with all items ready to preview & order.

### 6. Live Order Tracking & Cancellation
- After placing an order, status cards (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`) stream **directly into the chat** and on the **Orders** tab via SSE (with automatic reconnect replay).
- Click **Cancel Order** on the **Orders** tab (or ask Genie) while status is **`PLACED`** or **`ACCEPTED`**.

### 7. Connect External AI Assistants (MCP)
- Open the **Connect Assistant** tab to create/revoke personal bearer tokens, copy the `/mcp` URL, and copy the ready-to-paste Claude Desktop (`mcp-remote`) config snippet.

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
33 tests pass — covering the full diet matrix (`veg`, `jain`, `eggetarian`, `nonveg`), allergen synonyms, unknown allergen fail-closed refusal, constraint monotonicity, overnight IST opening hours, closed restaurants, confirmation ID expiry/reuse/cart-change/cross-user traps, ₹2,000 high-value reconfirmation, multi-restaurant cart append, `sanitize_message_history` turn ordering, bounded rate limiting, `LISTEN/NOTIFY` event deduplication, async Argon2 offloading, Postgres `chat_threads` persistence, persistent MCP client session extraction/cleanup, and prompt-injection stripping.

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

## Feature Status

| Requirement | Status | Details |
| --- | --- | --- |
| **M1** Auth & profile | Done | Signup/login with Argon2, diet (`veg`, `jain`, `eggetarian`, `nonveg`), allergens, budget, city/address; per-user isolation |
| **M2** Commerce API | Done | Search with cuisine/veg/price/rating/spice/ETA filters, overnight IST hours, closed-restaurant refusal, simulator lifecycle |
| **M3** MCP server (`/mcp`) | Done | Official `mcp` Python SDK 2.x Streamable HTTP, 8 typed tools, revocable SHA-256 bearer tokens, atomic single-use confirmation IDs |
| **M4** Genie agent | Done | LangGraph over real HTTP MCP client, multi-turn edits, 1 clarifying question, preview-before-yes, Postgres-persisted `chat_threads` |
| **M5** Guardrails in code | Done | `check_dish` at all 4 sites, fail-closed allergens/diets, monotonic constraints, >₹2,000 `RECONFIRM_REQUIRED`, prompt-injection descriptions stripped |
| **M6** Evals | Done | Multi-turn `evals/run.py` on 25 brief intents; real numbers below |
| **G1** Streaming + tool trace | Done | POST SSE via `fetch()` with collapsible tool-call rows |
| **G2** Preference memory | Done | Last 3 non-cancelled orders injected into Genie prompt |
| **G3** Live order tracking in chat | Done | Live SSE order-status cards pushed into chat with `Last-Event-ID`/`since_id` replay |
| **Bonus** Hinglish | Done | Prompt + Hinglish yes-words (`haan`, `order kar do`, `kardo`, `hanji`, etc.) |
| **Bonus** Group orders | Done | Public `/group/{share_token}` link for friends (no login), host guardrails enforced, atomic `mode="set"` merge |
| **Bonus** Voice ordering | Done | Speech-in (`SpeechRecognition` with live interim text, toggle-to-stop, inline error hints) and speech-out (`speechSynthesis` toggle with `en-IN → en-* → default` fallback, gesture unlock, per-message replay) |

### Deployment
- **Frontend:** Deployed on **Vercel** (`frontend/` root, Vite build), proxying `/api/*`, `/mcp`, and `/health` via [frontend/vercel.json](frontend/vercel.json). Verified live in an incognito window.
- **Backend:** Deployed on **Render** (`render.yaml`, Docker in **Singapore** matching Neon Postgres region).

### Test Logins & Automated Access
- **Interactive web app:** Click **Create account** on the login screen (no pre-seeded passwords are committed).
- **Automated tests / MCP clients:** Use `POST /api/eval/token` (documented below) to mint a fresh isolated user token for any diet/allergen/city/budget profile.

---

## AI Usage Log

This project was built with AI coding assistance (Antigravity / Gemini) for scaffolding the FastAPI/React structure, implementing the service layer and Alembic migrations, debugging real issues (Gemini `400 INVALID_ARGUMENT` turn-order sanitization, `replace_cart` rollback atomicity, group-order merge double-click race, persistent MCP session reuse cutting 5-call latency by 2.22×, Web Speech API voice-in/voice-out browser fixes), writing `pytest` / concurrency / MCP verification scripts, and drafting documentation. All code was verified end to end against Neon Postgres, the live MCP Streamable HTTP server, and the 25-intent eval suite.

---

## Docker
```bash
docker compose up --build
```
Single multi-stage Dockerfile builds the React SPA with Node 22, installs Python dependencies into `python:3.12-slim`, idempotently seeds Postgres on startup, and serves everything on port `8000`.

