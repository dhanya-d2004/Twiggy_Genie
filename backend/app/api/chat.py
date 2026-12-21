from __future__ import annotations

import json
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.agent.graph import clear_thread_state, run_genie_turn
from backend.app.api.auth import extract_raw_token, get_current_user_id
from backend.app.services.db import get_session
from backend.app.services.schemas import ChatRequest

router = APIRouter(prefix="/api/chat", tags=["chat"])


@router.post("")
async def chat_sse(
    body: ChatRequest,
    request: Request,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> StreamingResponse:
    """
    Stream Genie responses via SSE over POST (read with fetch() on the frontend).
    Emits events: token, tool_start, tool_end, cart, preview, order_status, error, done.
    """
    raw_token = extract_raw_token(request)
    if not raw_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing authentication token.")
    thread_id = body.thread_id or f"thread_{user_id}_{secrets.token_hex(4)}"

    async def stream():
        async for ev in run_genie_turn(
            user_id=user_id,
            bearer_token=raw_token,
            user_message=body.message,
            thread_id=thread_id,
        ):
            if await request.is_disconnected():
                break
            ev_name = ev.get("event", "message")
            ev_data = json.dumps(ev.get("data", {}), ensure_ascii=False)
            yield f"event: {ev_name}\ndata: {ev_data}\n\n"

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/reset")
async def reset_chat(
    body: ChatRequest,
    user_id: int = Depends(get_current_user_id),
) -> dict[str, bool]:
    if body.thread_id:
        clear_thread_state(user_id, body.thread_id)
    return {"ok": True}

