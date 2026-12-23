from __future__ import annotations

import json
import secrets
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from langchain_core.messages import AIMessage, HumanMessage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.agent.graph import clear_thread_state, load_thread_state, run_genie_turn
from backend.app.api.auth import extract_raw_token, get_current_user_id
from backend.app.services.db import get_session
from backend.app.services.models import ChatThread
from backend.app.services.schemas import ChatRequest

router = APIRouter(prefix="/api/chat", tags=["chat"])


def _extract_msg_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text", "")))
        return "".join(parts)
    return str(content or "")


@router.get("/history")
async def get_chat_history(
    thread_id: str | None = Query(default=None),
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """
    Reload persisted Genie conversation history from Postgres `chat_threads`.
    If `thread_id` is omitted, returns the user's most recently updated thread.
    """
    target_thread_id = (thread_id or "").strip() or None
    if target_thread_id is None:
        latest = await session.scalar(
            select(ChatThread)
            .where(ChatThread.user_id == user_id)
            .order_by(ChatThread.updated_at.desc())
            .limit(1)
        )
        if latest is None:
            return {
                "thread_id": None,
                "messages": [],
                "pending_confirmation_id": None,
                "awaiting_high_value": False,
                "last_preview": None,
            }
        target_thread_id = latest.thread_id

    state = await load_thread_state(user_id, target_thread_id)
    ui_messages: list[dict[str, Any]] = []
    for idx, msg in enumerate(state.messages):
        if isinstance(msg, HumanMessage):
            text = _extract_msg_text(msg.content).strip()
            if text:
                ui_messages.append({"id": f"h_u_{idx}", "role": "user", "content": text})
        elif isinstance(msg, AIMessage):
            text = _extract_msg_text(msg.content).strip()
            if text:
                ui_messages.append({"id": f"h_a_{idx}", "role": "assistant", "content": text})

    # Attach any active pending preview card to the final assistant message
    if state.pending_confirmation_id and state.last_preview and ui_messages:
        for m in reversed(ui_messages):
            if m["role"] == "assistant":
                m["preview"] = {
                    **state.last_preview,
                    "confirmation_id": state.pending_confirmation_id,
                    "reconfirm_step": state.awaiting_high_value,
                }
                break

    return {
        "thread_id": target_thread_id,
        "messages": ui_messages,
        "pending_confirmation_id": state.pending_confirmation_id,
        "awaiting_high_value": state.awaiting_high_value,
        "last_preview": state.last_preview,
    }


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

    req_id = request.headers.get("x-request-id") or f"chat_{secrets.token_hex(4)}"

    async def stream():
        async for ev in run_genie_turn(
            user_id=user_id,
            bearer_token=raw_token,
            user_message=body.message,
            thread_id=thread_id,
            request_id=req_id,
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
        await clear_thread_state(user_id, body.thread_id)
    return {"ok": True}

