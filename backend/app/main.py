from __future__ import annotations

import asyncio
import logging
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from backend.app.api import auth, cart, chat, eval as eval_api, group_orders, orders, profile, restaurants
from backend.app.mcp.server import mcp, mcp_app
from backend.app.services.config import ROOT_DIR, get_settings
from backend.app.services.db import close_db, get_engine, init_db
from backend.app.services.orders import order_notify_listener
from backend.app.simulator import simulator_loop

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("twiggy.app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    logger.info("Starting Twiggy & Genie (env=%s, sim_speed=%s)", settings.env, settings.sim_speed)
    if settings.database_url:
        await init_db()
    stop_event = asyncio.Event()
    sim_task = asyncio.create_task(simulator_loop(stop_event, interval_seconds=2.0))
    notify_task = asyncio.create_task(order_notify_listener(stop_event))
    try:
        async with mcp.session_manager.run():
            yield
    finally:
        stop_event.set()
        sim_task.cancel()
        notify_task.cancel()
        for task in (sim_task, notify_task):
            try:
                await task
            except asyncio.CancelledError:
                pass
        await close_db()
        logger.info("Shutdown complete.")


app = FastAPI(
    title="Twiggy & Genie API",
    version="1.0.0",
    lifespan=lifespan,
)

# Permissive CORS for local Vite dev server; single-origin in production Docker image
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", get_settings().base_url],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_id_logging_middleware(request: Request, call_next):
    req_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
    start = time.perf_counter()
    response = await call_next(request)
    dur_ms = int((time.perf_counter() - start) * 1000)
    response.headers["x-request-id"] = req_id
    # Never log Authorization headers or cookies/tokens!
    if request.url.path != "/health":
        logger.info(
            "req_id=%s method=%s path=%s status=%d duration_ms=%d",
            req_id,
            request.method,
            request.url.path,
            response.status_code,
            dur_ms,
        )
    return response


@app.get("/health")
@app.get("/api/health")
async def health() -> JSONResponse:
    db_ok = False
    try:
        engine = get_engine()
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False
    status_code = 200 if db_ok else 503
    return JSONResponse(
        status_code=status_code,
        content={"status": "ok" if db_ok else "degraded", "database": db_ok},
    )


# Register all /api routes FIRST before mounting MCP / static assets
app.include_router(auth.router)
app.include_router(profile.router)
app.include_router(restaurants.router)
app.include_router(cart.router)
app.include_router(orders.router)
app.include_router(group_orders.router)
app.include_router(chat.router)
app.include_router(eval_api.router)

# Serve built React SPA without swallowing /mcp or /api
FRONTEND_DIST = ROOT_DIR / "frontend" / "dist"
if FRONTEND_DIST.exists() and (FRONTEND_DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="assets")


def _serve_spa_index():
    index_file = FRONTEND_DIST / "index.html"
    if index_file.exists():
        return FileResponse(str(index_file))
    return JSONResponse({"service": "Twiggy & Genie API", "mcp_endpoint": "/mcp", "docs": "/docs"})


for _spa_path in ("/", "/login", "/signup", "/profile", "/orders", "/orders/{order_id}", "/connect", "/group", "/group/{share_token}"):
    app.add_api_route(_spa_path, _serve_spa_index, methods=["GET"], include_in_schema=False)


# Mount the complete MCP Streamable HTTP Starlette app (preserving all its auth middlewares!)
# so POST/GET/DELETE /mcp and /.well-known/oauth-protected-resource/mcp work natively.
app.mount("/", mcp_app)
