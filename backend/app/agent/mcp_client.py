from __future__ import annotations

import json
import os
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any, AsyncGenerator

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from backend.app.services.config import get_settings


def resolve_mcp_url() -> str:
    explicit = os.getenv("MCP_URL", "").strip()
    if explicit:
        return explicit
    return f"{get_settings().base_url}/mcp"


class TwiggyMCPClient:
    """
    Real MCP Streamable HTTP client using the official mcp SDK 2.x.
    Forwards the logged-in user's bearer token on every request to /mcp.

    Usage:
    - One-shot calls: `await TwiggyMCPClient(tok).call_tool("view_cart", {})`
    - Persistent session (reuses one HTTP client + MCP handshake across many calls):
        async with TwiggyMCPClient(tok) as client:
            tools = await client.list_tools()
            cart = await client.call_tool("view_cart", {})
    """

    def __init__(
        self,
        bearer_token: str,
        mcp_url: str | None = None,
        timeout: float = 20.0,
        request_id: str | None = None,
    ) -> None:
        self.bearer_token = bearer_token
        self.mcp_url = mcp_url or resolve_mcp_url()
        self.timeout = timeout
        self.request_id = request_id
        self._stack: AsyncExitStack | None = None
        self._active_session: ClientSession | None = None

    def _headers(self) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.bearer_token}",
            "Accept": "application/json, text/event-stream",
        }
        if self.request_id:
            headers["X-Request-ID"] = self.request_id
        return headers

    async def __aenter__(self) -> "TwiggyMCPClient":
        stack = AsyncExitStack()
        try:
            http_client = await stack.enter_async_context(
                httpx2.AsyncClient(headers=self._headers(), timeout=self.timeout)
            )
            read_stream, write_stream = await stack.enter_async_context(
                streamable_http_client(self.mcp_url, http_client=http_client)
            )
            mcp_session = await stack.enter_async_context(ClientSession(read_stream, write_stream))
            await mcp_session.initialize()
        except BaseException:
            await stack.aclose()
            raise
        self._stack = stack
        self._active_session = mcp_session
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        stack = self._stack
        self._stack = None
        self._active_session = None
        if stack is not None:
            try:
                await stack.aclose()
            except BaseException:
                # Ignore benign cancel-scope teardown noise on aborted SSE streams
                pass

    @asynccontextmanager
    async def session(self) -> AsyncGenerator[ClientSession, None]:
        if self._active_session is not None:
            yield self._active_session
            return
        async with httpx2.AsyncClient(headers=self._headers(), timeout=self.timeout) as http_client:
            async with streamable_http_client(self.mcp_url, http_client=http_client) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as mcp_session:
                    await mcp_session.initialize()
                    yield mcp_session

    async def list_tools(self) -> list[dict[str, Any]]:
        async with self.session() as s:
            resp = await s.list_tools()
            out: list[dict[str, Any]] = []
            for t in resp.tools:
                schema = getattr(t, "input_schema", None) or getattr(t, "inputSchema", None) or {}
                out.append(
                    {
                        "name": t.name,
                        "description": t.description or "",
                        "input_schema": schema,
                    }
                )
            return out

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        async with self.session() as s:
            res = await s.call_tool(name, arguments or {})
            return _extract_tool_result(res)


def _extract_tool_result(res: Any) -> dict[str, Any]:
    # Prefer structured_content / structuredContent if provided by SDK 2.x
    structured = getattr(res, "structured_content", None)
    if structured is None:
        structured = getattr(res, "structuredContent", None)
    if isinstance(structured, dict):
        return structured

    content = getattr(res, "content", None) or []
    texts: list[str] = []
    for block in content:
        txt = getattr(block, "text", None)
        if txt:
            texts.append(txt)
    joined = "\n".join(texts).strip()
    if joined:
        try:
            parsed = json.loads(joined)
            if isinstance(parsed, dict):
                return parsed
            return {"ok": not bool(getattr(res, "is_error", False)), "data": parsed}
        except Exception:
            return {
                "ok": not bool(getattr(res, "is_error", False)),
                "message": joined,
            }
    return {"ok": not bool(getattr(res, "is_error", False))}
