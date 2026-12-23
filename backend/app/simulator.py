from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

from sqlalchemy import select

from backend.app.services.config import utc_now
from backend.app.services.db import get_session_factory
from backend.app.services.models import Order, OrderEvent
from backend.app.services.orders import (
    next_status_after,
    notify_order_event_pg,
    publish_order_event,
    step_delay_seconds,
)

logger = logging.getLogger("twiggy.simulator")


async def advance_due_orders_once() -> int:
    """
    Select due orders using FOR UPDATE SKIP LOCKED, advance each by one lifecycle step,
    record an OrderEvent, and publish to SSE subscribers.
    """
    factory = get_session_factory()
    now = utc_now()
    advanced = 0
    published: list[tuple[str, str, str, int | None]] = []

    async with factory() as session:
        async with session.begin():
            stmt = (
                select(Order)
                .where(
                    Order.status.in_(["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY"]),
                    Order.next_transition_at.is_not(None),
                    Order.next_transition_at <= now,
                )
                .with_for_update(skip_locked=True)
                .limit(50)
            )
            due_orders = (await session.scalars(stmt)).all()
            for order in due_orders:
                nxt = next_status_after(order.status)
                if not nxt:
                    order.next_transition_at = None
                    continue
                order.status = nxt
                order.next_transition_at = (
                    now + timedelta(seconds=step_delay_seconds(nxt))
                    if next_status_after(nxt) is not None
                    else None
                )
                ev = OrderEvent(order_id=order.id, status=nxt, at=now)
                session.add(ev)
                await session.flush()
                await notify_order_event_pg(session, order.id, nxt, now.isoformat(), event_id=ev.id)
                published.append((order.id, nxt, now.isoformat(), ev.id))
                advanced += 1

    for order_id, status, at_iso, event_id in published:
        publish_order_event(order_id, status, at_iso, event_id=event_id)
    return advanced


async def simulator_loop(stop_event: asyncio.Event, interval_seconds: float = 2.0) -> None:
    """Background asyncio task ticking every 2 seconds."""
    logger.info("Order simulator loop started (interval=%.1fs)", interval_seconds)
    while not stop_event.is_set():
        try:
            count = await advance_due_orders_once()
            if count:
                logger.info("Simulator advanced %d order(s)", count)
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.warning("Simulator tick error: %s", exc)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval_seconds)
        except asyncio.TimeoutError:
            continue
    logger.info("Order simulator loop stopped")

