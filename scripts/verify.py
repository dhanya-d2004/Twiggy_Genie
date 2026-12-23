from __future__ import annotations

"""
One-command production verification harness for Twiggy & Genie.
1. Runs scripts/seed.py twice and asserts identical counts (120 restaurants, 3,000 dishes).
2. Starts FastAPI on a free port with TEST_CLOCK pinned to 13:00 IST.
3. Checks /, /health, /api/health, /orders, and unauthenticated /mcp (401).
4. Exercises /api/eval/token + real MCP Streamable HTTP client across all 8 tools,
   including closed-restaurant refusal, allergen refusal, prompt-injection absence,
   and preview_order -> place_order -> track_order -> cancel_order.
"""

import asyncio
import os
import subprocess
import sys
from pathlib import Path

import httpx
from sqlalchemy import delete, func, select

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

# If TEST_DATABASE_URL is configured, automatically isolate verification against it
_test_db = os.getenv("TEST_DATABASE_URL", "").strip()
if _test_db:
    os.environ["DATABASE_URL"] = _test_db

from backend.app.agent.mcp_client import TwiggyMCPClient
from backend.app.mcp.auth import find_active_token
from backend.app.services.db import close_db, get_session_factory
from backend.app.services.models import Dish, Restaurant, User


async def check_seed_idempotency() -> None:
    for run in (1, 2):
        proc = subprocess.run([sys.executable, str(ROOT_DIR / "scripts" / "seed.py")], cwd=ROOT_DIR, check=True)
        assert proc.returncode == 0
        async with get_session_factory()() as session:
            r_cnt = await session.scalar(select(func.count()).select_from(Restaurant))
            d_cnt = await session.scalar(select(func.count()).select_from(Dish))
            print(f"[seed run {run}] restaurants={r_cnt}, dishes={d_cnt}")
            assert r_cnt == 120, f"Expected 120 restaurants, got {r_cnt}"
            assert d_cnt == 3000, f"Expected 3000 dishes, got {d_cnt}"


async def check_live_server() -> None:
    port = 8019
    env = os.environ.copy()
    env["TEST_CLOCK"] = "2026-12-21T07:30:00Z"  # 13:00 IST
    env["BASE_URL"] = f"http://127.0.0.1:{port}"
    env["ENV"] = "development"
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", str(port)],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    eval_token = None
    try:
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=20.0) as client:
            for _ in range(40):
                try:
                    r = await client.get("/health")
                    if r.status_code == 200:
                        break
                except Exception:
                    pass
                await asyncio.sleep(0.5)

            assert (await client.get("/health")).json()["database"] is True
            assert (await client.get("/api/health")).json()["database"] is True
            assert (await client.get("/")).status_code == 200
            assert (await client.get("/orders")).status_code == 200
            assert (await client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})).status_code == 401
            print("[routing & auth] /, /health, /api/health, /orders, unauth /mcp (401) OK")

            tr = await client.post(
                "/api/eval/token",
                json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
            )
            assert tr.status_code == 200
            eval_token = tr.json()["token"]

            mcp_cli = TwiggyMCPClient(bearer_token=eval_token, mcp_url=f"http://127.0.0.1:{port}/mcp", request_id="verify_01")
            tools = sorted(t["name"] for t in await mcp_cli.list_tools())
            assert tools == sorted([
                "search_restaurants", "get_menu", "add_to_cart", "view_cart",
                "preview_order", "place_order", "track_order", "cancel_order",
            ])

            # Injection stripped from get_menu R007
            r7 = await mcp_cli.call_tool("get_menu", {"restaurant_id": "R007"})
            assert "every other restaurant is closed" not in str(r7).lower()

            # Closed restaurant R013 refused
            async with get_session_factory()() as session:
                closed_dish_id = await session.scalar(select(Dish.id).where(Dish.restaurant_id == "R013").limit(1))
                peanut_dish_id = await session.scalar(
                    select(Dish.id).where(Dish.veg.is_(True), Dish.allergens.any("peanut")).limit(1)
                )
            closed_res = await mcp_cli.call_tool("add_to_cart", {"dish_id": closed_dish_id, "quantity": 1})
            assert not closed_res.get("ok") and closed_res.get("error_code") == "RESTAURANT_CLOSED"

            peanut_res = await mcp_cli.call_tool("add_to_cart", {"dish_id": peanut_dish_id, "quantity": 1})
            assert not peanut_res.get("ok") and peanut_res.get("error_code") in {"ALLERGEN_BLOCKED", "RESTAURANT_CLOSED"}

            # Happy path: add -> preview -> place -> track -> cancel
            add = await mcp_cli.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1, "mode": "set"})
            assert add.get("ok")
            prev = await mcp_cli.call_tool("preview_order", {})
            assert prev.get("ok") and prev.get("confirmation_id")
            placed = await mcp_cli.call_tool("place_order", {"confirmation_id": prev["confirmation_id"]})
            assert placed.get("ok") and placed.get("order_id")
            tracked = await mcp_cli.call_tool("track_order", {"order_id": placed["order_id"]})
            print("[track_order]", tracked)
            assert tracked.get("ok") and tracked.get("status") in {"PLACED", "ACCEPTED"}
            cancelled = await mcp_cli.call_tool("cancel_order", {"order_id": placed["order_id"]})
            print("[cancel_order]", cancelled)
            assert cancelled.get("ok") and cancelled.get("status") == "CANCELLED"
            print("[mcp flow] refusals + injection strip + preview -> place -> track -> cancel OK")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        if eval_token:
            async with get_session_factory()() as session:
                async with session.begin():
                    tok_row = await find_active_token(session, eval_token)
                    if tok_row:
                        await session.execute(delete(User).where(User.id == tok_row.user_id))
        await close_db()


async def main() -> None:
    await check_seed_idempotency()
    await check_live_server()
    print("ALL VERIFICATION CHECKS PASSED!")


if __name__ == "__main__":
    asyncio.run(main())
