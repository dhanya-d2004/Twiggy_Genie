from __future__ import annotations

import json
import os
from contextlib import asynccontextmanager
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

    @asynccontextmanager
    async def session(self) -> AsyncGenerator[ClientSession, None]:
        headers = {
            "Authorization": f"Bearer {self.bearer_token}",
            "Accept": "application/json, text/event-stream",
        }
        if self.request_id:
            headers["X-Request-ID"] = self.request_id
        async with httpx2.AsyncClient(headers=headers, timeout=self.timeout) as http_client:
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

