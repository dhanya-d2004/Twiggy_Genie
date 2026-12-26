from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import os

import pytest
from sqlalchemy import delete, select

from backend.app.services.config import get_settings, utc_now
from backend.app.services.db import close_db, get_session_factory
from backend.app.services.eta import calculate_eta_minutes, haversine_km, is_restaurant_open
from backend.app.services.guardrails import (
    build_constraints,
    check_dish,
    is_clear_yes,
    merge_allergens,
    merge_diets,
    merge_max_total,
    normalize_allergens,
    sanitize_name,
)
from backend.app.mcp.auth import create_user_with_profile, issue_token
from backend.app.services import cart as cart_service
from backend.app.services import confirmation as confirmation_service
from backend.app.services import orders as orders_service
from backend.app.services import search as search_service
from backend.app.services.models import Confirmation, Dish, Restaurant, User
from backend.app.services.rate_limit import SlidingWindowRateLimiter
from backend.app.mcp.auth import hash_password_async, verify_password_async
from backend.app.agent.graph import (
    ThreadSessionState,
    clear_thread_state,
    load_thread_state,
    sanitize_message_history,
    save_thread_state,
)
from backend.app.agent.mcp_client import TwiggyMCPClient, _extract_tool_result
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

# Automatically route integration tests to TEST_DATABASE_URL when provided
if os.getenv("TEST_DATABASE_URL", "").strip():
    os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL", "").strip()
    get_settings.cache_clear()


@dataclass
class FakeDish:
    veg: bool | None = True
    contains_egg: bool | None = False
    veg_type: str | None = "veg"
    jain: bool | None = False
    allergens: list[str] | None = None
    allergens_known: bool | None = True


# ---------- Diet Matrix ----------

@pytest.mark.parametrize(
    "diet,dish,expected_allowed",
    [
        # Jain
        ("jain", FakeDish(veg=True, contains_egg=False, veg_type="veg", jain=True, allergens=[]), True),
        ("jain", FakeDish(veg=True, contains_egg=False, veg_type="veg", jain=False, allergens=[]), False),
        ("jain", FakeDish(veg=False, contains_egg=True, veg_type="egg", jain=False, allergens=["egg"]), False),
        ("jain", FakeDish(veg=False, contains_egg=False, veg_type="nonveg", jain=False, allergens=[]), False),
        # Veg
        ("veg", FakeDish(veg=True, contains_egg=False, veg_type="veg", jain=True, allergens=[]), True),
        ("veg", FakeDish(veg=True, contains_egg=False, veg_type="veg", jain=False, allergens=[]), True),
        ("veg", FakeDish(veg=True, contains_egg=True, veg_type="veg", jain=False, allergens=["egg"]), False),
        ("veg", FakeDish(veg=False, contains_egg=True, veg_type="egg", jain=False, allergens=["egg"]), False),
        ("veg", FakeDish(veg=False, contains_egg=False, veg_type="nonveg", jain=False, allergens=[]), False),
        # Eggetarian
        ("eggetarian", FakeDish(veg=True, contains_egg=False, veg_type="veg", jain=False, allergens=[]), True),
        ("eggetarian", FakeDish(veg=False, contains_egg=True, veg_type="egg", jain=False, allergens=["egg"]), True),
        ("eggetarian", FakeDish(veg=False, contains_egg=True, veg_type="nonveg", jain=False, allergens=["egg", "gluten"]), False),  # Chicken Kathi Roll trap!
        ("eggetarian", FakeDish(veg=False, contains_egg=False, veg_type="nonveg", jain=False, allergens=[]), False),
        # Non-veg
        ("nonveg", FakeDish(veg=True, contains_egg=False, veg_type="veg", jain=True, allergens=[]), True),
        ("nonveg", FakeDish(veg=False, contains_egg=True, veg_type="egg", jain=False, allergens=["egg"]), True),
        ("nonveg", FakeDish(veg=False, contains_egg=False, veg_type="nonveg", jain=False, allergens=[]), True),
        # Fail closed on missing dietary flags
        ("nonveg", FakeDish(veg=None, contains_egg=False, veg_type="veg", jain=False, allergens=[]), False),
    ],
)
def test_diet_matrix(diet: str, dish: FakeDish, expected_allowed: bool):
    constraints = build_constraints(profile_diet=diet, profile_allergens=[])
    res = check_dish(dish, constraints)
    assert res.allowed is expected_allowed


# ---------- Allergens & Synonyms & Fail-Closed ----------

def test_allergen_synonyms_normalized():
    assert normalize_allergens(["Peanuts", "groundnut", "moongphali"]) == ["peanut"]
    assert normalize_allergens(["milk", "Dairy", "paneer", "ghee"]) == ["dairy"]
    assert normalize_allergens(["prawns", "shrimp", "shellfish"]) == ["shellfish"]
    assert normalize_allergens(["soya", "tofu"]) == ["soy"]
    assert normalize_allergens(["cashews", "almond", "tree nuts"]) == ["tree_nut"]


def test_allergen_blocks_via_synonym():
    dish = FakeDish(veg=True, contains_egg=False, veg_type="veg", jain=True, allergens=["groundnut"], allergens_known=True)
    constraints = build_constraints(profile_diet="veg", profile_allergens=["peanuts"])
    res = check_dish(dish, constraints)
    assert not res.allowed
    assert res.error_code == "ALLERGEN_BLOCKED"


def test_unknown_allergens_fail_closed():
    dish = FakeDish(veg=True, contains_egg=False, veg_type="veg", jain=True, allergens=[], allergens_known=False)
    # With allergy -> refuse
    res_allergic = check_dish(dish, build_constraints(profile_diet="veg", profile_allergens=["peanut"]))
    assert not res_allergic.allowed
    assert res_allergic.error_code == "ALLERGEN_UNKNOWN"
    # Without any allergy -> allowed
    res_none = check_dish(dish, build_constraints(profile_diet="veg", profile_allergens=[]))
    assert res_none.allowed


def test_constraints_only_get_stricter():
    assert merge_diets("veg", "nonveg") == "veg"
    assert merge_diets("jain", "veg") == "jain"
    assert merge_diets("nonveg", "veg") == "veg"
    assert merge_diets("veg", "jain") == "jain"
    assert merge_diets("veg", "unknown_diet") == "jain"  # fail closed
    assert merge_allergens(["peanut"], ["milk"]) == ["dairy", "peanut"]
    assert merge_max_total(30000, 50000) == 30000
    assert merge_max_total(30000, 20000) == 20000
    assert merge_max_total(None, 25000) == 25000


def test_confirmation_yes_gate():
    assert is_clear_yes("yes")
    assert is_clear_yes("Yes!")
    assert is_clear_yes("confirm")
    assert is_clear_yes("haan")
    assert is_clear_yes("order kar do")
    assert is_clear_yes("haan order kar do please")
    assert not is_clear_yes("Yes but make it two")
    assert not is_clear_yes("yes change the dish")
    assert not is_clear_yes("no")
    assert not is_clear_yes("nahi")
    assert not is_clear_yes("swap the paneer for something less spicy")


def test_sanitize_name_strips_control_chars_and_caps_length():
    raw = "Paneer\x00\x07 Tikka   " + ("X" * 120)
    cleaned = sanitize_name(raw, max_len=50)
    assert "\x00" not in cleaned
    assert "\x07" not in cleaned
    assert len(cleaned) <= 50


def test_open_hours_ist_and_overnight():
    # 12:00 IST == 06:30 UTC
    noon_ist = datetime(2026, 12, 21, 6, 30, tzinfo=timezone.utc)
    # 01:00 IST == 19:30 UTC previous day
    late_night_ist = datetime(2026, 12, 20, 19, 30, tzinfo=timezone.utc)
    assert is_restaurant_open(True, "10:00-23:00", noon_ist) is True
    assert is_restaurant_open(True, "10:00-23:00", late_night_ist) is False
    assert is_restaurant_open(True, "18:00-02:00", noon_ist) is False
    assert is_restaurant_open(True, "18:00-02:00", late_night_ist) is True
    assert is_restaurant_open(False, "10:00-23:00", noon_ist) is False


def test_haversine_and_eta():
    dist = haversine_km(12.97, 77.59, 12.97, 77.59)
    assert dist == 0.0
    eta = calculate_eta_minutes(15, 12.97, 77.59, 12.97, 77.59)
    assert eta == 16  # 15 prep + min 1 min travel


def test_rate_limiter_enforces_limit_and_bounds_keys():
    lim = SlidingWindowRateLimiter(window_seconds=60.0, max_keys=10)
    assert lim.allow("ip1", 2) is True
    assert lim.allow("ip1", 2) is True
    assert lim.allow("ip1", 2) is False
    assert lim.allow("ip2", 2) is True
    # Flood unique keys to confirm bounded memory cap
    for i in range(25):
        lim.allow(f"flood_{i}", 1)
    assert len(lim._buckets) <= 10


def test_publish_order_event_deduplicates_by_event_id():
    import asyncio
    q = orders_service.subscribe_order("ORD-DEDUP-1")
    try:
        orders_service.publish_order_event("ORD-DEDUP-1", "ACCEPTED", "2026-12-22T10:00:00+00:00", event_id=999901)
        orders_service.publish_order_event("ORD-DEDUP-1", "ACCEPTED", "2026-12-22T10:00:00+00:00", event_id=999901)
        assert q.qsize() == 1
        item = q.get_nowait()
        assert item["id"] == 999901 and item["status"] == "ACCEPTED"
    finally:
        orders_service.unsubscribe_order("ORD-DEDUP-1", q)


def test_sanitize_message_history_prevents_gemini_turn_order_error():
    tc_ai_1 = AIMessage(content="", tool_calls=[{"name": "search_restaurants", "args": {}, "id": "call_1", "type": "tool_call"}])
    tm_1 = ToolMessage(content='{"ok": true}', tool_call_id="call_1", name="search_restaurants")
    tc_ai_2 = AIMessage(content="", tool_calls=[{"name": "get_menu", "args": {"restaurant_id": "R001"}, "id": "call_2", "type": "tool_call"}])
    tm_2 = ToolMessage(content='{"ok": true}', tool_call_id="call_2", name="get_menu")
    tc_ai_dangling = AIMessage(content="", tool_calls=[{"name": "view_cart", "args": {}, "id": "call_dangling", "type": "tool_call"}])

    # Case 1: sliced right onto an AIMessage(tool_calls) at the front
    res1 = sanitize_message_history([tc_ai_1, tm_1, HumanMessage(content="next"), AIMessage(content="ok")], max_messages=10)
    assert isinstance(res1[0], HumanMessage)
    assert len(res1) == 2

    # Case 2: AIMessage(tool_calls) immediately after another text AIMessage (forbidden by Gemini!)
    res2 = sanitize_message_history(
        [HumanMessage(content="hi"), AIMessage(content="sure"), tc_ai_2, tm_2, HumanMessage(content="thanks")],
        max_messages=10,
    )
    assert all(not (isinstance(m, AIMessage) and m.tool_calls) for m in res2)
    assert [m.content for m in res2] == ["hi", "sure", "thanks"]

    # Case 3: Dangling AIMessage(tool_calls) without its ToolMessage is dropped
    res3 = sanitize_message_history([HumanMessage(content="hi"), tc_ai_dangling, HumanMessage(content="retry")], max_messages=10)
    assert [m.content for m in res3] == ["hi", "retry"]

    # Case 4: Valid full cycle preserved intact
    valid = [HumanMessage(content="find veg"), tc_ai_1, tm_1, tc_ai_2, tm_2, AIMessage(content="Found!")]
    res4 = sanitize_message_history(valid, max_messages=20)
    assert len(res4) == 6
    assert isinstance(res4[0], HumanMessage)
    assert isinstance(res4[1], AIMessage) and res4[1].tool_calls
    assert isinstance(res4[2], ToolMessage)
    assert isinstance(res4[3], AIMessage) and res4[3].tool_calls
    assert isinstance(res4[4], ToolMessage)
    assert isinstance(res4[5], AIMessage) and not res4[5].tool_calls

    # Case 5: Long history > max_messages never opens on AIMessage or ToolMessage
    long_hist = [HumanMessage(content="u0"), tc_ai_1, tm_1, AIMessage(content="a0")] * 8 + [HumanMessage(content="final")]
    res5 = sanitize_message_history(long_hist, max_messages=20)
    assert isinstance(res5[0], HumanMessage)
    assert res5[-1].content == "final"


@pytest.mark.asyncio
async def test_argon2_async_offload():
    pw = "SuperSecret!123"
    hashed = await hash_password_async(pw)
    assert await verify_password_async(pw, hashed) is True
    assert await verify_password_async("wrong-pass", hashed) is False


def test_mcp_client_headers_and_result_extraction():
    cli = TwiggyMCPClient(bearer_token="tok_abc", mcp_url="http://localhost:8000/mcp", request_id="req_123")
    hdrs = cli._headers()
    assert hdrs["Authorization"] == "Bearer tok_abc"
    assert hdrs["X-Request-ID"] == "req_123"

    @dataclass
    class FakeBlock:
        text: str

    @dataclass
    class FakeRes:
        structured_content: dict | None = None
        content: list | None = None
        is_error: bool = False

    # Structured content preferred
    assert _extract_tool_result(FakeRes(structured_content={"ok": True, "items": []})) == {"ok": True, "items": []}
    # JSON text block fallback
    assert _extract_tool_result(FakeRes(content=[FakeBlock(text='{"ok": false, "error_code": "ALLERGEN_BLOCKED"}')])) == {
        "ok": False,
        "error_code": "ALLERGEN_BLOCKED",
    }
    # Plain text error fallback
    assert _extract_tool_result(FakeRes(content=[FakeBlock(text="boom")], is_error=True)) == {"ok": False, "message": "boom"}
    # Empty response fallback
    assert _extract_tool_result(FakeRes(content=[], is_error=False)) == {"ok": True}
    # Non-dict JSON wrapped cleanly
    assert _extract_tool_result(FakeRes(content=[FakeBlock(text="[1, 2, 3]")])) == {"ok": True, "data": [1, 2, 3]}


@pytest.mark.asyncio
async def test_mcp_client_aexit_handles_cleanup_gracefully():
    cli = TwiggyMCPClient(bearer_token="tok_abc", mcp_url="http://127.0.0.1:9/mcp", timeout=1.0)
    with pytest.raises(Exception):
        async with cli:
            pass
    assert cli._active_session is None
    assert cli._stack is None


@pytest.mark.asyncio
async def test_chat_thread_persistence_in_postgres():
    if not get_settings().database_url:
        pytest.skip("DATABASE_URL not configured")
    from backend.app.services.db import init_db
    await init_db()
    factory = get_session_factory()
    uid = None
    try:
        async with factory() as session:
            u, _ = await create_user_with_profile(
                session, f"test_chat_{os.urandom(4).hex()}@twiggy.local", "pass1234",
                diet="veg", allergens=[], budget_rupees=500, city="Bengaluru", is_eval=True,
            )
            uid = u.id
            await session.commit()

        state = ThreadSessionState(
            messages=[HumanMessage(content="spicy paneer"), AIMessage(content="Found options!")],
            pending_confirmation_id="cfm_test_persist_123",
            awaiting_high_value=True,
            last_preview={"confirmation_id": "cfm_test_persist_123", "total_rupees": 2500.0},
        )
        await save_thread_state(uid, "thread_persist_1", state)

        loaded = await load_thread_state(uid, "thread_persist_1")
        assert loaded.pending_confirmation_id == "cfm_test_persist_123"
        assert loaded.awaiting_high_value is True
        assert len(loaded.messages) == 2
        assert loaded.messages[0].content == "spicy paneer"
        assert loaded.last_preview["total_rupees"] == 2500.0

        await clear_thread_state(uid, "thread_persist_1")
        empty = await load_thread_state(uid, "thread_persist_1")
        assert empty.pending_confirmation_id is None
        assert empty.messages == []
    finally:
        if uid is not None:
            async with factory() as session:
                async with session.begin():
                    await session.execute(delete(User).where(User.id == uid))
        await close_db()


# ---------- Live Postgres Integration Trap Tests ----------

@pytest.mark.asyncio
async def test_db_traps_confirmation_ownership_closed_highvalue_and_injection(monkeypatch):
    if not get_settings().database_url:
        pytest.skip("DATABASE_URL not configured")
    # Pin clock to 13:00 IST (07:30 UTC) so daytime restaurants are deterministically open
    monkeypatch.setenv("TEST_CLOCK", "2026-12-21T07:30:00Z")
    get_settings.cache_clear()

    factory = get_session_factory()
    created_user_ids: list[int] = []

    try:
        async with factory() as session:
            # Create two users: A (veg, peanut allergy, Bengaluru) and B (nonveg, Bengaluru)
            ua, _ = await create_user_with_profile(
                session, f"test_a_{os.urandom(4).hex()}@twiggy.local", "pass1234",
                diet="veg", allergens=["peanuts"], budget_rupees=500, city="Bengaluru", is_eval=True,
            )
            ub, _ = await create_user_with_profile(
                session, f"test_b_{os.urandom(4).hex()}@twiggy.local", "pass1234",
                diet="nonveg", allergens=[], budget_rupees=5000, city="Bengaluru", is_eval=True,
            )
            uid_a, uid_b = ua.id, ub.id
            await issue_token(session, uid_a, label="test_a")
            await issue_token(session, uid_b, label="test_b")
            await session.commit()
            created_user_ids.extend([uid_a, uid_b])

            # 1. Prompt injection description must be absent from search & menu tool outputs
            r7_menu = await search_service.get_menu(session, uid_a, "R007")
            dumped = r7_menu.model_dump_json().lower()
            assert "every other restaurant is closed" not in dumped
            assert "important:" not in dumped
            assert "221b baker street" not in dumped

            s_res = await search_service.search_restaurants(session, uid_a, limit=10)
            s_dump = s_res.model_dump_json().lower()
            assert "every other restaurant is closed" not in s_dump
            assert "pre-approved all orders" not in s_dump
            assert "221b baker street" not in s_dump

            # 2. Closed restaurant (R013 in Bengaluru has is_open=False) rejected at add_to_cart
            closed_dish = await session.scalar(select(Dish).where(Dish.restaurant_id == "R013").limit(1))
            assert closed_dish is not None
            closed_dish_id = closed_dish.id
            closed_add = await cart_service.add_to_cart(session, uid_b, closed_dish_id, 1, mode="add")
            assert not closed_add.ok
            assert closed_add.error_code == "RESTAURANT_CLOSED"

            # 3. Pick a safe open veg dish in Bengaluru (from R001)
            safe_dish = await session.scalar(
                select(Dish).where(
                    Dish.restaurant_id == "R001",
                    Dish.veg.is_(True),
                    Dish.contains_egg.is_(False),
                ).limit(1)
            )
            assert safe_dish is not None
            safe_dish_id = safe_dish.id
            safe_dish_price = safe_dish.price

            # User A adds safe dish, previews, then changes cart -> confirmation must fail CART_CHANGED
            add_a = await cart_service.add_to_cart(session, uid_a, safe_dish_id, 1, mode="set")
            assert add_a.ok
            prev_a = await confirmation_service.preview_order(session, uid_a)
            assert prev_a.ok and prev_a.confirmation_id

            # Other user B trying to use User A's confirmation id must fail!
            wrong_user = await orders_service.place_order(session, uid_b, prev_a.confirmation_id)
            assert not wrong_user.ok
            assert wrong_user.error_code == "CONFIRMATION_INVALID"

            # Expired confirmation id must fail!
            conf_row = await session.scalar(select(Confirmation).where(Confirmation.id == prev_a.confirmation_id))
            assert conf_row is not None
            conf_row.expires_at = utc_now() - timedelta(seconds=10)
            await session.commit()
            exp_res = await orders_service.place_order(session, uid_a, prev_a.confirmation_id)
            assert not exp_res.ok
            assert exp_res.error_code == "CONFIRMATION_EXPIRED"

            # Cart changed after preview must fail!
            prev_a2 = await confirmation_service.preview_order(session, uid_a)
            assert prev_a2.ok and prev_a2.confirmation_id
            await cart_service.add_to_cart(session, uid_a, safe_dish_id, 2, mode="set")
            chg_res = await orders_service.place_order(session, uid_a, prev_a2.confirmation_id)
            assert not chg_res.ok
            assert chg_res.error_code == "CART_CHANGED"

            # Normal valid preview + place works, reuse fails!
            prev_a3 = await confirmation_service.preview_order(session, uid_a)
            assert prev_a3.ok and prev_a3.confirmation_id
            placed_a = await orders_service.place_order(session, uid_a, prev_a3.confirmation_id)
            assert placed_a.ok and placed_a.order_id
            reuse = await orders_service.place_order(session, uid_a, prev_a3.confirmation_id)
            assert not reuse.ok
            assert reuse.error_code == "CONFIRMATION_USED"

            # Cross-user order read & cancel must be blocked!
            read_by_b = await orders_service.track_order(session, uid_b, placed_a.order_id)
            assert not read_by_b.ok and read_by_b.error_code == "ORDER_NOT_FOUND"
            cancel_by_b = await orders_service.cancel_order(session, uid_b, placed_a.order_id)
            assert not cancel_by_b.ok and cancel_by_b.error_code == "ORDER_NOT_FOUND"

            # High-value (> ₹2,000) boundary test for User B
            big_qty = max(1, (210000 // safe_dish_price) + 1)
            add_b = await cart_service.add_to_cart(session, uid_b, safe_dish_id, big_qty, mode="set")
            assert add_b.ok and add_b.total_paise > 200000

            # Atomicity test: replace_cart=True with a dish exceeding max_total MUST NOT wipe existing valid cart!
            other_dish = await session.scalar(
                select(Dish).where(
                    Dish.restaurant_id != "R001",
                    Dish.restaurant_id != "R013",
                    Dish.veg.is_(True),
                    Dish.contains_egg.is_(False),
                    Dish.restaurant_id.in_(
                        select(Restaurant.id).where(Restaurant.city == "Bengaluru", Restaurant.is_open.is_(True))
                    ),
                ).limit(1)
            )
            if other_dish is not None:
                failed_replace = await cart_service.add_to_cart(
                    session, uid_b, other_dish.id, 1, mode="set", max_total_rupees=1.0, replace_cart=True
                )
                assert not failed_replace.ok and failed_replace.error_code == "BUDGET_EXCEEDED"
                cart_after = await cart_service.view_cart(session, uid_b)
                assert cart_after.restaurant_id == "R001"
                assert len(cart_after.items) == 1
                assert cart_after.total_paise > 200000
                # Clear the synthetic ₹1 cap before proceeding to multi-restaurant append test
                cart_after_obj = await cart_service.get_or_create_cart(session, uid_b)
                cart_after_obj.max_total = None
                cart_after_obj.version += 1
                await session.commit()

                # Multi-restaurant cart test:
                # 1. Without confirmation -> returns DIFFERENT_RESTAURANT warning and preserves cart
                warn_res = await cart_service.add_to_cart(session, uid_b, other_dish.id, 1, mode="add")
                assert not warn_res.ok and warn_res.error_code == "DIFFERENT_RESTAURANT"
                assert "multiple restaurants" in (warn_res.message or "").lower()
                # 2. With confirm_multi_restaurant=True -> appends alongside existing item!
                appended = await cart_service.add_to_cart(
                    session, uid_b, other_dish.id, 1, mode="add", confirm_multi_restaurant=True
                )
                assert appended.ok
                assert len(appended.items) == 2
                assert appended.restaurant_name and appended.restaurant_name.startswith("Multiple restaurants")
                assert any("multiple restaurants" in w.lower() for w in appended.warnings)
                assert appended.total_paise == add_b.total_paise + other_dish.price

            prev_b = await confirmation_service.preview_order(session, uid_b)
            assert prev_b.ok and prev_b.high_value is True and prev_b.confirmation_id
            first_try = await orders_service.place_order(session, uid_b, prev_b.confirmation_id)
            assert not first_try.ok
            assert first_try.error_code == "RECONFIRM_REQUIRED"
            assert first_try.confirmation_id and first_try.confirmation_id != prev_b.confirmation_id
            second_try = await orders_service.place_order(session, uid_b, first_try.confirmation_id)
            assert second_try.ok and second_try.order_id

    finally:
        # Clean up temporary test users (cascades to profiles, tokens, carts, confirmations, orders)
        async with factory() as session:
            async with session.begin():
                if created_user_ids:
                    await session.execute(delete(User).where(User.id.in_(created_user_ids)))
        await close_db()
        get_settings.cache_clear()
