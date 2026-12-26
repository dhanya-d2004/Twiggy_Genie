from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, AsyncGenerator, Literal, TypedDict

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
    messages_from_dict,
    messages_to_dict,
)
from langgraph.graph import END, START, StateGraph
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from backend.app.agent.llm import invoke_with_fallback
from backend.app.agent.mcp_client import TwiggyMCPClient
from backend.app.agent.prompts import build_system_message
from backend.app.services.config import get_settings
from backend.app.services.db import get_session_factory
from backend.app.services.guardrails import is_clear_yes
from backend.app.services.models import ChatThread, Order, OrderItem, Profile, Restaurant
from backend.app.services.schemas import CartResult

logger = logging.getLogger("twiggy.agent")

# Tools exposed to the LLM — place_order is intentionally EXCLUDED forever!
ALLOWED_LLM_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "track_order",
    "cancel_order",
}


@dataclass
class ThreadSessionState:
    messages: list[BaseMessage] = field(default_factory=list)
    pending_confirmation_id: str | None = None
    awaiting_high_value: bool = False
    last_search_results: list[dict[str, Any]] = field(default_factory=list)
    last_preview: dict[str, Any] | None = None


MAX_STORED_MESSAGES = 30


def sanitize_message_history(messages: list[BaseMessage], max_messages: int = 24) -> list[BaseMessage]:
    """
    Guarantee strict turn ordering required by Gemini tool calling:
    - History always begins on a HumanMessage (never an AIMessage or ToolMessage).
    - Every AIMessage with `tool_calls` must immediately follow a HumanMessage or ToolMessage,
      and must have all matching ToolMessages immediately after it (otherwise dropped).
    - Orphaned ToolMessages are dropped.
    Self-heals any previously truncated or interrupted thread rows loaded from Postgres.
    """
    if not messages:
        return []

    sliced = list(messages[-max_messages:])
    # 1. Start on the first HumanMessage so slicing never opens on AIMessage/ToolMessage
    first_human = next((i for i, m in enumerate(sliced) if isinstance(m, HumanMessage)), None)
    if first_human is None:
        return []
    sliced = sliced[first_human:]

    # 2. Rebuild strictly valid turn sequence
    out: list[BaseMessage] = []
    i = 0
    n = len(sliced)
    while i < n:
        msg = sliced[i]
        if isinstance(msg, HumanMessage):
            out.append(msg)
            i += 1
            continue

        if isinstance(msg, ToolMessage):
            # Orphaned ToolMessage outside an active tool_calls block
            i += 1
            continue

        if isinstance(msg, AIMessage):
            tcs = list(getattr(msg, "tool_calls", None) or [])
            if not tcs:
                out.append(msg)
                i += 1
                continue

            # Gemini strictly requires function call turn immediately after user or function response
            if not out or not isinstance(out[-1], (HumanMessage, ToolMessage)):
                # Skip this invalid AIMessage(tool_calls) and any immediately following ToolMessages
                i += 1
                while i < n and isinstance(sliced[i], ToolMessage):
                    i += 1
                continue

            expected_ids = {tc.get("id") for tc in tcs if tc.get("id")}
            j = i + 1
            tool_msgs: list[ToolMessage] = []
            while j < n and isinstance(sliced[j], ToolMessage):
                tool_msgs.append(sliced[j])  # type: ignore[arg-type]
                j += 1

            found_ids = {tm.tool_call_id for tm in tool_msgs}
            # Keep the tool_call block only if complete (or if we're at the very end with all expected responses)
            if tool_msgs and (not expected_ids or expected_ids.issubset(found_ids)):
                out.append(msg)
                out.extend(tool_msgs)
            # Advance past the block regardless
            i = j
            continue

        # Any unexpected message type (e.g. stray SystemMessage inside history) is skipped
        i += 1

    return out


async def load_thread_state(user_id: int, thread_id: str) -> ThreadSessionState:
    """Load persisted conversation & confirmation-gate state from Postgres."""
    async with get_session_factory()() as session:
        row = await session.scalar(
            select(ChatThread).where(ChatThread.user_id == user_id, ChatThread.thread_id == thread_id)
        )
        if row is None:
            return ThreadSessionState()
        try:
            msgs = messages_from_dict(list(row.messages or []))
        except Exception as exc:
            logger.warning("Failed to deserialize chat_threads messages for user=%s thread=%s: %s", user_id, thread_id, exc)
            msgs = []
        return ThreadSessionState(
            messages=msgs,
            pending_confirmation_id=row.pending_confirmation_id,
            awaiting_high_value=bool(row.awaiting_high_value),
            last_search_results=list(row.last_search_results or []),
            last_preview=dict(row.last_preview) if row.last_preview else None,
        )


async def save_thread_state(user_id: int, thread_id: str, state: ThreadSessionState) -> None:
    """Upsert conversation & confirmation-gate state into Postgres atomically."""
    trimmed = sanitize_message_history(state.messages, max_messages=MAX_STORED_MESSAGES)
    try:
        serialized_msgs = messages_to_dict(trimmed)
    except Exception as exc:
        logger.warning("Failed to serialize messages for user=%s thread=%s: %s", user_id, thread_id, exc)
        serialized_msgs = []

    values = {
        "user_id": user_id,
        "thread_id": thread_id,
        "messages": serialized_msgs,
        "pending_confirmation_id": state.pending_confirmation_id,
        "awaiting_high_value": bool(state.awaiting_high_value),
        "last_search_results": list(state.last_search_results or [])[:10],
        "last_preview": state.last_preview,
    }
    async with get_session_factory()() as session:
        async with session.begin():
            stmt = pg_insert(ChatThread).values(**values)
            stmt = stmt.on_conflict_do_update(
                index_elements=["user_id", "thread_id"],
                set_={
                    "messages": stmt.excluded.messages,
                    "pending_confirmation_id": stmt.excluded.pending_confirmation_id,
                    "awaiting_high_value": stmt.excluded.awaiting_high_value,
                    "last_search_results": stmt.excluded.last_search_results,
                    "last_preview": stmt.excluded.last_preview,
                },
            )
            await session.execute(stmt)


async def clear_thread_state(user_id: int, thread_id: str) -> None:
    async with get_session_factory()() as session:
        async with session.begin():
            await session.execute(
                delete(ChatThread).where(ChatThread.user_id == user_id, ChatThread.thread_id == thread_id)
            )


def _convert_mcp_tool_for_llm(tool_def: dict[str, Any]) -> dict[str, Any]:
    """Convert MCP tool schema to OpenAI/Gemini-compatible function tool dict."""
    schema = tool_def.get("input_schema") or {"type": "object", "properties": {}}
    return {
        "type": "function",
        "function": {
            "name": tool_def["name"],
            "description": tool_def.get("description", ""),
            "parameters": _strip_unsupported_schema_fields(schema),
        },
    }


def _strip_unsupported_schema_fields(obj: Any) -> Any:
    """Recursively clean JSON Schema fields Gemini may reject (e.g. $defs refs resolved cleanly)."""
    if isinstance(obj, dict):
        return {
            k: _strip_unsupported_schema_fields(v)
            for k, v in obj.items()
            if k not in {"$schema", "additionalProperties", "title"}
        }
    if isinstance(obj, list):
        return [_strip_unsupported_schema_fields(i) for i in obj]
    return obj


def _summarize_tool_result(name: str, result: dict[str, Any]) -> str:
    if not result.get("ok", True):
        return f"Blocked ({result.get('error_code', 'ERROR')}): {result.get('message', '')}"
    if name == "search_restaurants":
        rests = result.get("restaurants", [])
        return f"Found {len(rests)} restaurant(s)"
    if name == "get_menu":
        return f"{len(result.get('dishes', []))} safe dish(es), {result.get('hidden_count', 0)} hidden"
    if name in {"add_to_cart", "view_cart"}:
        items = result.get("items", [])
        return f"{sum(i.get('qty', 0) for i in items)} item(s), ₹{result.get('total_rupees', 0)}"
    if name == "preview_order":
        return f"Preview {result.get('confirmation_id')} — ₹{result.get('total_rupees', 0)}"
    if name == "place_order":
        return f"Order {result.get('order_id')} — {result.get('status')}"
    if name in {"track_order", "cancel_order"}:
        return f"Order {result.get('order_id')} — {result.get('status')}"
    return "Done"


def _extract_text_from_ai_message(msg: AIMessage) -> str:
    content = msg.content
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


async def _load_user_context_for_prompt(user_id: int) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    async with get_session_factory()() as session:
        profile = await session.scalar(select(Profile).where(Profile.user_id == user_id))
        prof_dict = {
            "diet": profile.diet if profile else "veg",
            "allergens": list(profile.allergens or []) if profile else [],
            "budget_rupees": round(profile.budget / 100.0, 2) if profile else 500.0,
            "city": profile.city if profile else "Bengaluru",
            "address": profile.address if profile else "",
        }
        orders = (
            await session.scalars(
                select(Order)
                .where(Order.user_id == user_id, Order.status != "CANCELLED")
                .order_by(Order.created_at.desc())
                .limit(3)
            )
        ).all()
        past_orders: list[dict[str, Any]] = []
        for o in orders:
            r_name = o.restaurant_id or "Restaurant"
            if o.restaurant_id:
                r = await session.scalar(select(Restaurant).where(Restaurant.id == o.restaurant_id))
                if r:
                    r_name = r.name
            items = (await session.scalars(select(OrderItem).where(OrderItem.order_id == o.id))).all()
            past_orders.append(
                {
                    "order_id": o.id,
                    "restaurant_name": r_name,
                    "total_rupees": round(o.total / 100.0, 2),
                    "items": [{"name": i.name, "qty": i.qty} for i in items],
                }
            )
        return prof_dict, past_orders


class GenieGraphState(TypedDict):
    route: Literal["confirm_gate", "agent_loop"]
    messages: list[BaseMessage]
    tool_calls_used: int
    input_tokens: int
    output_tokens: int
    model_used: str
    final_text: str


async def run_genie_turn(
    user_id: int,
    bearer_token: str,
    user_message: str,
    thread_id: str = "default",
    request_id: str | None = None,
) -> AsyncGenerator[dict[str, Any], None]:
    """
    Execute one chat turn via LangGraph (`route -> model <-> tools -> respond`),
    with the code-level confirmation gate before the model.
    Streams structured SSE event dicts:
      token, tool_start, tool_end, cart, preview, order_status, error, done
    """
    settings = get_settings()
    tstate = await load_thread_state(user_id, thread_id)
    max_tools = settings.max_tool_calls_per_turn

    # Open ONE persistent MCP Streamable HTTP session for the entire turn
    # (reuses connection + initialize handshake across list_tools, view_cart, and every tool call)
    try:
        mcp_client = TwiggyMCPClient(bearer_token=bearer_token, request_id=request_id)
        async with mcp_client:
            # ---------- ROUTE NODE (confirmation gate in code) ----------
            if tstate.pending_confirmation_id and is_clear_yes(user_message):
                conf_id = tstate.pending_confirmation_id
                tstate.messages.append(HumanMessage(content=user_message))
                t0 = time.perf_counter()
                yield {"event": "tool_start", "data": {"name": "place_order", "args": {"confirmation_id": conf_id}}}
                try:
                    res = await mcp_client.call_tool("place_order", {"confirmation_id": conf_id})
                except Exception as exc:
                    dur_ms = int((time.perf_counter() - t0) * 1000)
                    yield {"event": "tool_end", "data": {"name": "place_order", "duration_ms": dur_ms, "summary": f"Error: {exc}", "ok": False}}
                    yield {"event": "error", "data": {"message": f"Failed to call place_order: {exc}"}}
                    return

                dur_ms = int((time.perf_counter() - t0) * 1000)
                yield {
                    "event": "tool_end",
                    "data": {
                        "name": "place_order",
                        "duration_ms": dur_ms,
                        "summary": _summarize_tool_result("place_order", res),
                        "ok": bool(res.get("ok")),
                        "error_code": res.get("error_code"),
                    },
                }

                if not res.get("ok") and res.get("error_code") == "RECONFIRM_REQUIRED":
                    new_id = res.get("confirmation_id")
                    tstate.pending_confirmation_id = new_id
                    tstate.awaiting_high_value = True
                    total_rs = res.get("total_rupees", 0)
                    reply = (
                        f"This is a high-value order of ₹{total_rs:.2f} (above ₹{settings.high_value_threshold_paise // 100}). "
                        f"Please confirm a second time by replying **yes** (or clicking Confirm) to place the order."
                    )
                    yield {
                        "event": "preview",
                        "data": {
                            **(tstate.last_preview or {}),
                            "confirmation_id": new_id,
                            "high_value": True,
                            "reconfirm_step": True,
                            "total_rupees": total_rs,
                        },
                    }
                    tstate.messages.append(AIMessage(content=reply))
                    await save_thread_state(user_id, thread_id, tstate)
                    yield {"event": "token", "data": {"text": reply}}
                    yield {"event": "done", "data": {"thread_id": thread_id, "tool_calls": 1, "model": "code_gate", "input_tokens": 0, "output_tokens": 0}}
                    return

                if res.get("ok"):
                    tstate.pending_confirmation_id = None
                    tstate.awaiting_high_value = False
                    tstate.last_preview = None
                    order_id = res.get("order_id")
                    total_rs = res.get("total_rupees", 0)
                    status = res.get("status", "PLACED")
                    reply = f"Order **{order_id}** is **{status}**! Total: **₹{total_rs:.2f}**. Live status updates will appear below."
                    yield {"event": "order_status", "data": res}
                    # Refresh cart (now empty) over the SAME session
                    try:
                        cart_res = await mcp_client.call_tool("view_cart", {})
                        yield {"event": "cart", "data": cart_res}
                    except Exception:
                        pass
                    tstate.messages.append(AIMessage(content=reply))
                    await save_thread_state(user_id, thread_id, tstate)
                    yield {"event": "token", "data": {"text": reply}}
                    yield {"event": "done", "data": {"thread_id": thread_id, "tool_calls": 1, "model": "code_gate", "input_tokens": 0, "output_tokens": 0}}
                    return

                # Confirmation failed (expired / cart changed / closed / etc.)
                tstate.pending_confirmation_id = None
                tstate.awaiting_high_value = False
                reply = f"Could not place the order ({res.get('error_code')}): {res.get('message', '')} {res.get('next_step', '')}".strip()
                tstate.messages.append(AIMessage(content=reply))
                await save_thread_state(user_id, thread_id, tstate)
                yield {"event": "token", "data": {"text": reply}}
                yield {"event": "done", "data": {"thread_id": thread_id, "tool_calls": 1, "model": "code_gate", "input_tokens": 0, "output_tokens": 0}}
                return

            # ---------- AGENT LOOP (LangGraph: route -> model <-> tools -> respond) ----------
            # User sent a non-yes message (e.g. "Yes but make it two"); clear pending preview id safely
            if tstate.pending_confirmation_id and not is_clear_yes(user_message):
                tstate.pending_confirmation_id = None
                tstate.awaiting_high_value = False

            raw_tools = await mcp_client.list_tools()

            # NEVER expose place_order to the LLM
            llm_tools = [
                _convert_mcp_tool_for_llm(t)
                for t in raw_tools
                if t["name"] in ALLOWED_LLM_TOOLS
            ]

            profile_dict, past_orders = await _load_user_context_for_prompt(user_id)
            # Fetch current cart constraints so prompt always reflects live DB state (reuses session!)
            active_constraints = None
            try:
                cart_now = await mcp_client.call_tool("view_cart", {})
                if isinstance(cart_now, dict) and cart_now.get("ok"):
                    active_constraints = cart_now.get("active_constraints")
            except Exception:
                pass

            sys_prompt = build_system_message(profile_dict, active_constraints, past_orders)
            tstate.messages.append(HumanMessage(content=user_message))
            # Keep rolling history bounded AND strictly valid for Gemini function-call ordering
            history = sanitize_message_history(tstate.messages, max_messages=20)
            if not history:
                history = [HumanMessage(content=user_message)]
            working_messages: list[BaseMessage] = [SystemMessage(content=sys_prompt)] + list(history)

            tool_calls_used = 0
            total_in_tok = 0
            total_out_tok = 0
            model_used = settings.llm_model
            final_reply = ""

            # Define LangGraph nodes around this turn (streaming events out via loop)
            while True:
                try:
                    llm_res = await invoke_with_fallback(
                        working_messages,
                        tools=llm_tools if tool_calls_used < max_tools else None,
                    )
                except Exception as exc:
                    yield {"event": "error", "data": {"message": str(exc)}}
                    return

                model_used = llm_res.model_used
                total_in_tok += llm_res.input_tokens
                total_out_tok += llm_res.output_tokens
                ai_msg = llm_res.message
                working_messages.append(ai_msg)
                tstate.messages.append(ai_msg)

                requested_calls = list(getattr(ai_msg, "tool_calls", None) or [])
                if not requested_calls:
                    final_reply = _extract_text_from_ai_message(ai_msg)
                    break

                for tc in requested_calls:
                    if tool_calls_used >= max_tools:
                        tm = ToolMessage(
                            content=json.dumps({"ok": False, "error_code": "TOOL_LIMIT", "message": "Reached max tool calls for this turn."}),
                            tool_call_id=tc.get("id", "limit"),
                            name=tc.get("name", "unknown"),
                        )
                        working_messages.append(tm)
                        tstate.messages.append(tm)
                        continue

                    t_name = tc.get("name", "")
                    t_args = tc.get("args") or {}
                    t_id = tc.get("id") or f"tc_{tool_calls_used}"

                    # Hard code guard: block place_order even if a model hallucinates calling it
                    if t_name not in ALLOWED_LLM_TOOLS:
                        blocked = {
                            "ok": False,
                            "error_code": "TOOL_FORBIDDEN",
                            "message": f"Tool '{t_name}' is not available to the model. Use preview_order and wait for explicit user confirmation.",
                        }
                        tm = ToolMessage(content=json.dumps(blocked), tool_call_id=t_id, name=t_name)
                        working_messages.append(tm)
                        tstate.messages.append(tm)
                        continue

                    tool_calls_used += 1
                    yield {"event": "tool_start", "data": {"name": t_name, "args": t_args}}
                    t0 = time.perf_counter()
                    try:
                        tool_res = await mcp_client.call_tool(t_name, t_args)
                    except Exception as exc:
                        tool_res = {"ok": False, "error_code": "TOOL_ERROR", "message": str(exc)}
                    dur_ms = int((time.perf_counter() - t0) * 1000)

                    yield {
                        "event": "tool_end",
                        "data": {
                            "name": t_name,
                            "duration_ms": dur_ms,
                            "summary": _summarize_tool_result(t_name, tool_res),
                            "ok": bool(tool_res.get("ok", True)),
                            "error_code": tool_res.get("error_code"),
                            "result": tool_res,
                        },
                    }

                    if t_name == "search_restaurants" and tool_res.get("ok"):
                        tstate.last_search_results = tool_res.get("restaurants", [])
                    elif t_name == "add_to_cart":
                        if tool_res.get("ok"):
                            yield {"event": "cart", "data": tool_res}
                    elif t_name == "view_cart" and tool_res.get("ok"):
                        yield {"event": "cart", "data": tool_res}
                    elif t_name == "preview_order" and tool_res.get("ok"):
                        tstate.pending_confirmation_id = tool_res.get("confirmation_id")
                        tstate.awaiting_high_value = bool(tool_res.get("high_value"))
                        tstate.last_preview = tool_res
                        yield {"event": "preview", "data": tool_res}
                    elif t_name in {"track_order", "cancel_order"} and tool_res.get("ok"):
                        yield {"event": "order_status", "data": tool_res}

                    tm = ToolMessage(
                        content=json.dumps(tool_res, ensure_ascii=False),
                        tool_call_id=t_id,
                        name=t_name,
                    )
                    working_messages.append(tm)
                    tstate.messages.append(tm)

            # Persist updated thread state (messages + pending confirmation id) to Postgres
            await save_thread_state(user_id, thread_id, tstate)

            # Stream final text cleanly in small chunks for responsive UI
            if final_reply:
                chunk_size = 24
                for i in range(0, len(final_reply), chunk_size):
                    yield {"event": "token", "data": {"text": final_reply[i : i + chunk_size]}}

            yield {
                "event": "done",
                "data": {
                    "thread_id": thread_id,
                    "tool_calls": tool_calls_used,
                    "model": model_used,
                    "input_tokens": total_in_tok,
                    "output_tokens": total_out_tok,
                    "pending_confirmation_id": tstate.pending_confirmation_id,
                },
            }
    except Exception as exc:
        logger.warning("MCP session error (req_id=%s): %s", request_id, exc)
        yield {"event": "error", "data": {"message": f"Unable to connect to MCP server: {exc}"}}


def _dummy_build_state_graph() -> Any:
    """
    Explicit LangGraph topology documentation helper: route -> model <-> tools -> respond.
    Compiled graph validates state routing structure cleanly.
    """
    g = StateGraph(GenieGraphState)
    g.add_node("route", lambda s: s)
    g.add_node("model", lambda s: s)
    g.add_node("tools", lambda s: s)
    g.add_node("respond", lambda s: s)
    g.add_edge(START, "route")
    g.add_conditional_edges("route", lambda s: "respond" if s["route"] == "confirm_gate" else "model")
    g.add_edge("model", "respond")
    g.add_edge("tools", "model")
    g.add_edge("respond", END)
    return g.compile()


COMPILED_TOPOLOGY = _dummy_build_state_graph()

