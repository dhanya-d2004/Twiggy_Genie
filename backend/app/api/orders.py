from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.auth import get_current_user_id
from backend.app.services import confirmation as confirmation_service
from backend.app.services import orders as orders_service
from backend.app.services.db import get_session
from backend.app.services.schemas import (
    OrderListItem,
    OrderOut,
    PlaceOrderRequest,
    PlaceOrderResult,
    PreviewResult,
)

router = APIRouter(prefix="/api/orders", tags=["orders"])


@router.get("", response_model=list[OrderListItem])
async def get_orders(
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> list[OrderListItem]:
    return await orders_service.list_orders(session, user_id)


@router.post("/preview", response_model=PreviewResult)
async def preview(
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> PreviewResult:
    res = await confirmation_service.preview_order(session, user_id)
    if not res.ok:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=res.model_dump())
    return res


@router.post("", response_model=PlaceOrderResult)
async def create_order(
    body: PlaceOrderRequest,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> PlaceOrderResult:
    res = await orders_service.place_order(session, user_id, body.confirmation_id)
    if not res.ok:
        http_status = status.HTTP_409_CONFLICT if res.error_code == "RECONFIRM_REQUIRED" else status.HTTP_400_BAD_REQUEST
        raise HTTPException(status_code=http_status, detail=res.model_dump())
    return res


@router.get("/{order_id}", response_model=OrderOut)
async def get_order(
    order_id: str,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> OrderOut:
    res = await orders_service.track_order(session, user_id, order_id)
    if not res.ok:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=res.model_dump())
    return res


@router.post("/{order_id}/cancel", response_model=OrderOut)
async def cancel(
    order_id: str,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> OrderOut:
    res = await orders_service.cancel_order(session, user_id, order_id)
    if not res.ok:
        code = status.HTTP_404_NOT_FOUND if res.error_code == "ORDER_NOT_FOUND" else status.HTTP_409_CONFLICT
        raise HTTPException(status_code=code, detail=res.model_dump())
    return res


@router.get("/{order_id}/events")
async def order_events_sse(
    order_id: str,
    request: Request,
    since_id: int | None = None,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> StreamingResponse:
    # Enforce ownership before opening stream
    initial = await orders_service.track_order(session, user_id, order_id)
    if not initial.ok:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=initial.model_dump())

    # Determine replay cursor from explicit ?since_id= or standard Last-Event-ID header
    cursor: int | None = since_id
    if cursor is None:
        raw_last = request.headers.get("last-event-id", "").strip()
        if raw_last.isdigit():
            cursor = int(raw_last)

    queue = orders_service.subscribe_order(order_id)

    async def event_generator():
        try:
            if cursor is not None:
                # Replay only missed events after cursor
                missed = [h for h in initial.history if (h.id is not None and h.id > cursor)]
                for h in missed:
                    yield f"id: {h.id}\nevent: order_status\ndata: {json.dumps({'id': h.id, 'order_id': initial.order_id, 'status': h.status, 'at': h.at})}\n\n"
            else:
                last_id = initial.history[-1].id if initial.history else None
                id_line = f"id: {last_id}\n" if last_id is not None else ""
                yield f"{id_line}event: order_status\ndata: {json.dumps({'id': last_id, 'order_id': initial.order_id, 'status': initial.status, 'history': [h.model_dump() for h in initial.history], 'eta_at': initial.eta_at})}\n\n"

            if initial.status in {"DELIVERED", "CANCELLED"}:
                return
            while True:
                if await request.is_disconnected():
                    break
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15.0)
                    ev_id = event.get("id")
                    id_line = f"id: {ev_id}\n" if ev_id is not None else ""
                    yield f"{id_line}event: order_status\ndata: {json.dumps(event)}\n\n"
                    if event.get("status") in {"DELIVERED", "CANCELLED"}:
                        break
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            orders_service.unsubscribe_order(order_id, queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )

