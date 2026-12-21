from __future__ import annotations

import asyncio
import secrets
from collections import defaultdict
from datetime import timedelta
from typing import Any

from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.services.cart import effective_constraints_for, load_cart_bundle
from backend.app.services.config import get_settings, utc_now
from backend.app.services.confirmation import generate_confirmation_id
from backend.app.services.eta import compute_eta_at, is_restaurant_open
from backend.app.services.guardrails import check_dish, sanitize_name
from backend.app.services.models import (
    CartItem,
    Confirmation,
    Order,
    OrderEvent,
    OrderItem,
    Restaurant,
)
from backend.app.services.schemas import OrderEventOut, OrderItemOut, OrderListItem, OrderOut, PlaceOrderResult

# In-memory SSE pub/sub per order (single-instance design; documented in ARCHITECTURE.md)
_order_subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = defaultdict(set)

STATUS_FLOW = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
CANCELLABLE_STATUSES = {"PLACED", "ACCEPTED"}

# Real-world step durations in seconds before dividing by SIM_SPEED
BASE_STEP_SECONDS: dict[str, int] = {
    "PLACED": 60,           # -> ACCEPTED
    "ACCEPTED": 90,         # -> PREPARING
    "PREPARING": 180,       # -> OUT_FOR_DELIVERY
    "OUT_FOR_DELIVERY": 240,  # -> DELIVERED
}


def next_status_after(status: str) -> str | None:
    if status not in STATUS_FLOW:
        return None
    idx = STATUS_FLOW.index(status)
    if idx + 1 >= len(STATUS_FLOW):
        return None
    return STATUS_FLOW[idx + 1]


def step_delay_seconds(current_status: str) -> float:
    base = BASE_STEP_SECONDS.get(current_status, 60)
    speed = max(get_settings().sim_speed, 0.1)
    return max(2.0, base / speed)


def subscribe_order(order_id: str) -> asyncio.Queue[dict[str, Any]]:
    q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=32)
    _order_subscribers[order_id].add(q)
    return q


def unsubscribe_order(order_id: str, q: asyncio.Queue[dict[str, Any]]) -> None:
    subs = _order_subscribers.get(order_id)
    if subs:
        subs.discard(q)
        if not subs:
            _order_subscribers.pop(order_id, None)


def publish_order_event(order_id: str, status: str, at_iso: str) -> None:
    payload = {"order_id": order_id, "status": status, "at": at_iso}
    for q in list(_order_subscribers.get(order_id, ())):
        try:
            q.put_nowait(payload)
        except asyncio.QueueFull:
            pass


async def place_order(session: AsyncSession, user_id: int, confirmation_id: str) -> PlaceOrderResult:
    """
    Atomically consume confirmation_id and place the order.
    Enforces:
    - confirmation belongs to user_id, unused, unexpired
    - cart version still matches preview
    - restaurant still open
    - every dish still passes check_dish
    - cart total <= active max_total
    - above ₹2,000: first call consumes preview id and returns RECONFIRM_REQUIRED with a second id;
      only the second id actually places the order.
    """
    conf_id = (confirmation_id or "").strip()
    if not conf_id:
        return PlaceOrderResult(
            ok=False,
            error_code="CONFIRMATION_REQUIRED",
            message="A valid confirmation_id from preview_order is required.",
            next_step="Call preview_order first and get explicit user confirmation.",
        )

    now = utc_now()
    settings = get_settings()

    # Check if this confirmation exists and diagnose failure accurately (without leaking other users' data)
    existing = await session.scalar(select(Confirmation).where(Confirmation.id == conf_id))
    if existing is None or existing.user_id != user_id:
        return PlaceOrderResult(
            ok=False,
            error_code="CONFIRMATION_INVALID",
            message="Invalid confirmation id for this user.",
            next_step="Call preview_order to obtain a fresh confirmation_id.",
        )
    if existing.used_at is not None:
        return PlaceOrderResult(
            ok=False,
            error_code="CONFIRMATION_USED",
            message="This confirmation id has already been used.",
            next_step="Call preview_order to create a new confirmation_id.",
        )
    if existing.expires_at <= now:
        return PlaceOrderResult(
            ok=False,
            error_code="CONFIRMATION_EXPIRED",
            message="This confirmation id has expired.",
            next_step="Call preview_order to get a fresh confirmation_id and confirm again.",
        )

    existing_snapshot = dict(existing.snapshot) if existing.snapshot else {}

    # Atomic single-use claim using SQL UPDATE ... WHERE used_at IS NULL AND expires_at > :now
    claim_stmt = text(
        """
        UPDATE confirmations
        SET used_at = :now
        WHERE id = :id
          AND user_id = :uid
          AND used_at IS NULL
          AND expires_at > :now
        RETURNING cart_version, total, is_high_value_reconfirm
        """
    )
    row = (await session.execute(claim_stmt, {"now": now, "id": conf_id, "uid": user_id})).first()
    if row is None:
        await session.rollback()
        return PlaceOrderResult(
            ok=False,
            error_code="CONFIRMATION_EXPIRED",
            message="Confirmation id could not be consumed (expired or already used).",
            next_step="Call preview_order to get a fresh confirmation_id.",
        )

    conf_cart_version, conf_total, is_reconfirm = int(row[0]), int(row[1]), bool(row[2])

    # Re-load current cart and verify version + open hours + guardrails + total
    profile, cart, item_pairs, rest = await load_cart_bundle(session, user_id)
    if cart.version != conf_cart_version:
        await session.rollback()
        return PlaceOrderResult(
            ok=False,
            error_code="CART_CHANGED",
            message="Your cart changed after the preview was generated.",
            next_step="Call preview_order again to review the updated cart and get a new confirmation_id.",
        )
    if not item_pairs or rest is None:
        await session.rollback()
        return PlaceOrderResult(
            ok=False,
            error_code="EMPTY_CART",
            message="Your cart is empty.",
            next_step="Add dishes to your cart and call preview_order.",
        )
    if not is_restaurant_open(rest.is_open, rest.open_hours, now):
        await session.rollback()
        return PlaceOrderResult(
            ok=False,
            error_code="RESTAURANT_CLOSED",
            message=f"{sanitize_name(rest.name)} is now closed ({rest.open_hours} IST) and cannot take orders.",
            next_step="Choose an open restaurant instead.",
        )

    constraints = effective_constraints_for(profile, cart)
    live_total = 0
    max_prep = 0
    for ci, dish in item_pairs:
        chk = check_dish(dish, constraints)
        if not chk.allowed:
            await session.rollback()
            return PlaceOrderResult(
                ok=False,
                error_code=chk.error_code,
                message=f"Order blocked because '{sanitize_name(dish.name)}' violates constraints: {chk.reason}",
                next_step="Remove the blocked item and preview again.",
            )
        live_total += dish.price * ci.qty
        if dish.prep_min > max_prep:
            max_prep = dish.prep_min

    if live_total != conf_total:
        await session.rollback()
        return PlaceOrderResult(
            ok=False,
            error_code="PRICE_CHANGED",
            message="Prices changed since the preview was created.",
            next_step="Call preview_order again to review the updated total.",
        )

    if constraints.max_total_paise is not None and live_total > constraints.max_total_paise:
        await session.rollback()
        return PlaceOrderResult(
            ok=False,
            error_code="BUDGET_EXCEEDED",
            message=f"Order total ₹{live_total / 100:.2f} exceeds active cap ₹{constraints.max_total_paise / 100:.2f}.",
            next_step="Reduce cart total to stay within your budget limit.",
        )

    # High-value (> ₹2,000) two-step gate
    if live_total > settings.high_value_threshold_paise and not is_reconfirm:
        second_id = generate_confirmation_id()
        expires_at = now + timedelta(seconds=settings.confirm_ttl_seconds)
        second_conf = Confirmation(
            id=second_id,
            user_id=user_id,
            cart_version=cart.version,
            snapshot=existing_snapshot,
            total=live_total,
            is_high_value_reconfirm=True,
            parent_confirmation_id=conf_id,
            expires_at=expires_at,
            used_at=None,
        )
        session.add(second_conf)
        await session.commit()
        return PlaceOrderResult(
            ok=False,
            error_code="RECONFIRM_REQUIRED",
            confirmation_id=second_id,
            total_rupees=round(live_total / 100.0, 2),
            total_paise=live_total,
            message=(
                f"This order is ₹{live_total / 100:.2f} (above ₹{settings.high_value_threshold_paise / 100:.0f}). "
                f"Please confirm a second time using confirmation_id '{second_id}'."
            ),
            next_step="Ask the user for a second explicit confirmation before calling place_order with the new confirmation_id.",
        )

    # All checks passed — create Order, OrderItems, initial OrderEvent, and clear cart in same transaction
    from backend.app.services.eta import calculate_eta_minutes

    eta_min = calculate_eta_minutes(max_prep, rest.lat, rest.lng, profile.lat, profile.lng)
    eta_at = compute_eta_at(now, eta_min)
    order_id = f"ORD-{secrets.token_hex(4).upper()}"

    order = Order(
        id=order_id,
        user_id=user_id,
        restaurant_id=rest.id,
        confirmation_id=conf_id,
        status="PLACED",
        total=live_total,
        address=profile.address,
        eta_at=eta_at,
        next_transition_at=now + timedelta(seconds=step_delay_seconds("PLACED")),
    )
    session.add(order)
    await session.flush()

    for ci, dish in item_pairs:
        session.add(
            OrderItem(
                order_id=order_id,
                dish_id=dish.id,
                name=sanitize_name(dish.name, max_len=80),
                unit_price=dish.price,
                qty=ci.qty,
            )
        )

    session.add(OrderEvent(order_id=order_id, status="PLACED", at=now))

    # Clear cart items and reset cart restaurant + session-only overrides (profile remains intact)
    await session.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
    cart.restaurant_id = None
    cart.extra_allergens = []
    cart.diet_override = None
    cart.max_total = None
    cart.version += 1

    await session.commit()
    publish_order_event(order_id, "PLACED", now.isoformat())

    return PlaceOrderResult(
        ok=True,
        order_id=order_id,
        status="PLACED",
        total_rupees=round(live_total / 100.0, 2),
        total_paise=live_total,
        eta_at=eta_at.isoformat(),
        confirmation_id=conf_id,
        message=f"Order {order_id} placed successfully!",
    )


async def _order_to_out(session: AsyncSession, order: Order) -> OrderOut:
    rest_name = None
    if order.restaurant_id:
        rest = await session.scalar(select(Restaurant).where(Restaurant.id == order.restaurant_id))
        if rest:
            rest_name = sanitize_name(rest.name, max_len=80)
    items = (await session.scalars(select(OrderItem).where(OrderItem.order_id == order.id).order_by(OrderItem.id.asc()))).all()
    events = (await session.scalars(select(OrderEvent).where(OrderEvent.order_id == order.id).order_by(OrderEvent.at.asc(), OrderEvent.id.asc()))).all()
    return OrderOut(
        ok=True,
        order_id=order.id,
        restaurant_id=order.restaurant_id,
        restaurant_name=rest_name,
        status=order.status,
        total_rupees=round(order.total / 100.0, 2),
        total_paise=order.total,
        address=order.address,
        eta_at=order.eta_at.isoformat() if order.eta_at else None,
        created_at=order.created_at.isoformat() if order.created_at else None,
        items=[
            OrderItemOut(
                dish_id=i.dish_id,
                name=i.name,
                unit_price_rupees=round(i.unit_price / 100.0, 2),
                unit_price_paise=i.unit_price,
                qty=i.qty,
            )
            for i in items
        ],
        history=[OrderEventOut(status=e.status, at=e.at.isoformat()) for e in events],
    )


async def track_order(session: AsyncSession, user_id: int, order_id: str) -> OrderOut:
    order = await session.scalar(select(Order).where(Order.id == order_id.strip(), Order.user_id == user_id))
    if not order:
        return OrderOut(
            ok=False,
            error_code="ORDER_NOT_FOUND",
            message=f"Order '{order_id}' was not found for your account.",
            next_step="Verify the order_id from your orders list.",
        )
    return await _order_to_out(session, order)


async def list_orders(session: AsyncSession, user_id: int, limit: int = 20) -> list[OrderListItem]:
    orders = (
        await session.scalars(
            select(Order).where(Order.user_id == user_id).order_by(Order.created_at.desc()).limit(limit)
        )
    ).all()
    out: list[OrderListItem] = []
    for o in orders:
        rest_name = None
        if o.restaurant_id:
            rest = await session.scalar(select(Restaurant).where(Restaurant.id == o.restaurant_id))
            if rest:
                rest_name = sanitize_name(rest.name, max_len=80)
        items = (await session.scalars(select(OrderItem).where(OrderItem.order_id == o.id))).all()
        out.append(
            OrderListItem(
                order_id=o.id,
                restaurant_name=rest_name,
                status=o.status,
                total_rupees=round(o.total / 100.0, 2),
                total_paise=o.total,
                eta_at=o.eta_at.isoformat(),
                created_at=o.created_at.isoformat(),
                item_count=sum(i.qty for i in items),
            )
        )
    return out


async def cancel_order(session: AsyncSession, user_id: int, order_id: str) -> OrderOut:
    order = await session.scalar(
        select(Order).where(Order.id == order_id.strip(), Order.user_id == user_id).with_for_update()
    )
    if not order:
        return OrderOut(
            ok=False,
            error_code="ORDER_NOT_FOUND",
            message=f"Order '{order_id}' was not found for your account.",
            next_step="Check the order_id and try again.",
        )
    if order.status not in CANCELLABLE_STATUSES:
        out = await _order_to_out(session, order)
        out.ok = False
        out.error_code = "CANNOT_CANCEL"
        out.message = f"Order {order.id} is already in status '{order.status}' and can only be cancelled while PLACED or ACCEPTED."
        out.next_step = "Track the order for live updates instead."
        return out

    now = utc_now()
    order.status = "CANCELLED"
    order.next_transition_at = None
    session.add(OrderEvent(order_id=order.id, status="CANCELLED", at=now))
    await session.commit()
    publish_order_event(order.id, "CANCELLED", now.isoformat())
    return await _order_to_out(session, order)
