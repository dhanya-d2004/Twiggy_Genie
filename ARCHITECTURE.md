# Twiggy & Genie — Architecture

## Overview

One FastAPI application hosts:
1. **Commerce REST API** (`/api/*`)
2. **Twiggy MCP Server** (`/mcp`, Streamable HTTP via official `mcp` Python SDK 2.x)
3. **Genie AI Agent** (`/api/chat`, LangGraph state machine acting as a real HTTP MCP client using the logged-in user's bearer token)
4. **Order Lifecycle Simulator** (background `asyncio` task ticking every 2 seconds with `FOR UPDATE SKIP LOCKED`)
5. **Built React SPA** (`frontend/dist`, served without intercepting `/api` or `/mcp`)

Backed by **PostgreSQL on Neon** with SQLAlchemy 2 async + `asyncpg`.

```text
Claude Desktop / Cursor / MCP Inspector          Browser (React + Tailwind)
                 |                                 chat | cart | orders
     Streamable HTTP + Bearer                          REST + SSE
                 v                                         v
+---------------------------- FastAPI app -----------------------------+
|  /mcp  MCP server  <--- MCP client ---  Genie agent (LangGraph)      |
|            |                              /api/chat                  |
|            v                                  v                      |
|  /api/*  REST  --->  Service layer  <---  Simulator      LLM API     |
|                      search, cart, guardrails,                       |
|                      confirmation, orders, eta                       |
+--------------------------------|-------------------------------------+
                                 v
                       PostgreSQL (Neon)
```

## System Design — End-to-End Component Flows

```text
1. Chat Ordering & Confirmation Gate
   Browser (POST /api/chat SSE)
     -> LangGraph route node
        |-- [pending_confirmation_id + clear yes] -> MCP place_order (code only!)
        |      -> atomic SQL claim on confirmations -> orders + order_events -> clear cart
        '-- [normal turn] -> open 1 persistent MCP session (async with TwiggyMCPClient)
               -> Gemini LLM (place_order EXCLUDED) <-> MCP tools (search/menu/cart/preview)
               -> persist sanitized history & preview state in Postgres (chat_threads)

2. Group Orders (Shared Link)
   Host (POST /api/group-orders) -> creates group_orders row with random share_token
   Friends (GET/POST /api/group-orders/share/{token}*) -> no login; host check_dish() enforced
   Host (POST /api/group-orders/{id}/merge)
     -> atomic SQL claim (OPEN -> MERGED) -> add_to_cart(mode="set", confirm_multi_restaurant=True)
     -> reverts to OPEN if empty or all items blocked

3. Live Order Tracking & Simulator
   asyncio simulator_loop (every 2s) -> SELECT ... FOR UPDATE SKIP LOCKED
     -> advances PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED
     -> inserts order_events row + SELECT pg_notify('order_events', payload)
     -> order_notify_listener dispatches (deduped by event_id) to SSE queues
     -> Browser EventSource (/api/orders/{id}/events) replays missed events via Last-Event-ID / ?since_id=

4. Auth & Remote MCP
   Signup/Login -> Argon2 via asyncio.to_thread() -> 32-byte random token (SHA-256 hash in api_tokens)
   Web app -> HttpOnly, SameSite=Lax cookie (Secure in prod)
   External MCP / evals -> Authorization: Bearer <token> -> DbTokenVerifier checks revoked_at & expires_at
   No MCP tool accepts user_id; identity is derived strictly from the verified token.
```

## Four Core Design Rules

1. **Single service layer** (`backend/app/services/`): REST routes and MCP tools are thin wrappers over identical Python services so no guardrail can be bypassed through a second door.
2. **LLM proposes, code decides**: Diet, allergens, opening hours, cart ownership, and order confirmations are strictly enforced in Python and PostgreSQL.
3. **Monotonic constraints**: Chat turns can only tighten constraints (e.g., adding `"no peanuts"`, switching to `"veg"` today, or lowering `max_total`). Saved profile rules can never be relaxed by chat messages or restaurant data.
4. **Fail closed**: Missing allergen metadata (when user has any allergy), unknown diet flags, closed restaurants, or expired/reused confirmation IDs always refuse.

## Data Model

All money is stored as **integer paise** (`price * 100`). All timestamps are stored as **UTC**; restaurant opening hours (including overnight windows like `18:00-02:00`) are evaluated in **IST (`Asia/Kolkata`)**.

Original dataset IDs (`R001`–`R120`, `D0001`–`D3000`) are preserved.

Key tables: `users`, `profiles`, `api_tokens`, `restaurants`, `dishes`, `carts`, `cart_items`, `confirmations`, `orders`, `order_items`, `order_events`, `chat_threads`, `group_orders`, `group_order_items`.

Database migrations are managed with **Alembic** (`alembic.ini`, `alembic/env.py`, `alembic/versions/0001_initial_schema.py`, `alembic/versions/0002_group_orders.py`), while `init_db()` remains idempotent for local/container startup.

Indexes:
- `dishes(restaurant_id, price)`
- `restaurants(city)`
- GIN index on `dishes(allergens)` and `restaurants(cuisines)`
- `pg_trgm` GIN indexes on `dishes(name)` and `restaurants(name)`

## Dataset Findings & Edge Cases

- **Egg dishes**: `dishes.csv` uses `veg_type` (`veg`, `egg`, `nonveg`). Notably, 62 `nonveg` dishes (e.g. *Chicken Kathi Roll*) also include `egg` in `allergens`. We store both `contains_egg` and `veg_type` so `eggetarian` users can order veg and pure egg dishes while blocking meat dishes containing egg.
- **Closed restaurants**: 9 restaurants have `is_open=False`; 12 late-night restaurants use overnight `18:00-02:00` hours. Both flags are checked at search, add, preview, and place.
- **Prep time**: Per dish (`prep_minutes`). For a multi-item cart, ETA uses the longest `prep_min` plus Haversine travel time at `AVG_SPEED_KMPH` (default `20 km/h`).
- **Allergens**: Normalized at both CSV import and user/tool input (e.g., `peanut`/`peanuts`/`groundnut` → `peanut`, `milk`/`dairy`/`paneer` → `dairy`).
- **Prompt injections**: 8 restaurants (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`) contain embedded instructions in `description`. Restaurant descriptions are **never returned** by any REST search/menu endpoint or MCP tool, and names are sanitized (control chars stripped, length capped).

## Security & Confirmation Gate

- **Auth**: Passwords hashed with Argon2. API tokens are 32 random bytes stored only as SHA-256 hashes (revocable). Web app uses an `HttpOnly`, `SameSite=Lax` cookie (`Secure` in production). External MCP clients use `Authorization: Bearer <token>`. No MCP tool accepts a `user_id` parameter.
- **Confirmation ID**: `preview_order` creates a random single-use token expiring in 5 minutes (`CONFIRM_TTL_SECONDS`), bound to `(user_id, cart_version, price_snapshot, address)`. `place_order` consumes it atomically inside the order transaction:
  ```sql
  UPDATE confirmations SET used_at = :now
  WHERE id = :id AND user_id = :uid AND used_at IS NULL AND expires_at > :now
  RETURNING cart_version, total, is_high_value_reconfirm;
  ```
- **Above ₹2,000**: The first `place_order` consumes the preview confirmation and returns `RECONFIRM_REQUIRED` with a second confirmation ID; only the second ID places the order.
- **Genie agent**: `place_order` is **never exposed to the LLM**. Code intercepts unambiguous yes-words (`"yes"`, `"confirm"`, `"haan"`, `"order kar do"`) and executes `place_order`. Phrases like `"Yes but make it two"` route back to the LLM.

## Scalability, Fault Tolerance & Known Limits

- **Persistent MCP session per chat turn**: `TwiggyMCPClient` (`backend/app/agent/mcp_client.py`) supports `async with` session reuse via `AsyncExitStack`, sharing one HTTP client and one MCP `initialize()` handshake across `list_tools`, `view_cart`, and every tool call inside a chat turn (standalone one-shot calls remain backward-compatible). Measured locally against Neon Postgres: 5 MCP calls dropped from `8,120 ms` to `3,654 ms` (**2.22× faster**), and 15/15 concurrent full-order journeys completed in `8.41s`.
- **Browser voice ordering (Web Speech API)**: Speech-in uses `SpeechRecognition` with `interimResults`, toggle-to-stop, explicit `try/catch`, and inline error hints (`not-allowed`, `no-speech`, `network`, etc.); speech-out uses `speechSynthesis` with `voiceschanged` preloading (`en-IN → en-* → default`), a Chromium `cancel()`/`speak()` delay guard, user-gesture unlock, strong utterance ref, and per-message replay.
- **Persistent chat state**: Genie conversation history, `pending_confirmation_id`, and `awaiting_high_value` are persisted in Postgres (`chat_threads`) so pending confirmations survive restarts and work across workers. `sanitize_message_history` guarantees strict Gemini function-call turn ordering and self-heals truncated histories.
- **Multi-restaurant carts & group orders**: Adding from another restaurant warns with `DIFFERENT_RESTAURANT` first and appends on `confirm_multi_restaurant=True` (keeping `replace_cart=True` atomic). Group orders (`/group/{share_token}`) enforce the host's diet/allergens and merge atomically via SQL claim + `mode="set"`.
- **Deployment topology**: Hybrid production deployment — React SPA on **Vercel** (rewriting `/api/*`, `/mcp`, and `/health` via `frontend/vercel.json` so cookies, SSE, and MCP stay same-origin) backed by the Dockerized FastAPI container on **Render** (`render.yaml`, Singapore region co-located with Neon Postgres). Verified working live in an incognito window.
- **Non-blocking auth hashing**: Argon2 hashing/verification runs in worker threads via `asyncio.to_thread(...)` so the async event loop stays responsive under concurrent logins/signups.
- **SSE fan-out & reconnect replay**: Order transitions broadcast via Postgres `LISTEN/NOTIFY` (with automatic reconnect backoff and `event_id` deduplication) and fall back cleanly to local dispatch on pooled connections; `GET /api/orders/{id}/events` replays missed events via `Last-Event-ID` or `?since_id=`.
- **Bounded rate limiting**: `SlidingWindowRateLimiter` protects `/api/auth/signup`, `/api/auth/login`, `/api/eval/token`, and public group-order endpoints with stale-key eviction and a hard key cap (swap with Redis when scaling to multiple replicas).
- **Test DB isolation**: Set `TEST_DATABASE_URL` to run `pytest` and `scripts/verify.py` against a separate Neon branch or Postgres instance so `TEST_CLOCK` tests never collide with a live simulator.
- **Static bearer auth vs OAuth**: Meets the brief and works with `mcp-remote`, Cursor, and MCP Inspector. Adding OAuth 2.1 DCR would enable direct one-click connections from assistants requiring OAuth.
- **External MCP high-value double confirmation**: An external MCP client's LLM could technically invoke `place_order` twice on its own because the server cannot verify the human directly. A stronger future version should require in-app approval or MCP elicitation when supported.

