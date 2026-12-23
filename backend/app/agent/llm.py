from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage
from langchain_google_genai import ChatGoogleGenerativeAI

from backend.app.services.config import get_settings

logger = logging.getLogger("twiggy.llm")


@dataclass
class LLMCallResult:
    message: AIMessage
    model_used: str
    input_tokens: int = 0
    output_tokens: int = 0


def _extract_usage(msg: AIMessage) -> tuple[int, int]:
    usage = getattr(msg, "usage_metadata", None) or {}
    in_tok = int(usage.get("input_tokens", 0) or 0)
    out_tok = int(usage.get("output_tokens", 0) or 0)
    return in_tok, out_tok


def _is_retryable_error(exc: Exception) -> bool:
    s = str(exc).lower()
    return any(
        tok in s
        for tok in ("429", "resource_exhausted", "quota", "rate limit", "503", "unavailable", "500", "internal", "overloaded", "deadline_exceeded")
    )


def _create_chat_model(model_name: str, api_key: str, timeout: float = 30.0) -> ChatGoogleGenerativeAI:
    kwargs: dict[str, Any] = {
        "model": model_name,
        "google_api_key": api_key,
        "max_retries": 0,  # we handle retry + fallback explicitly
        "timeout": timeout,
    }
    # Gemini 3.x models use fixed sampling defaults and warn if `temperature` is passed
    if "gemini-3" not in model_name.lower():
        kwargs["temperature"] = 0.1
    return ChatGoogleGenerativeAI(**kwargs)


async def invoke_with_fallback(
    messages: list[BaseMessage],
    tools: list[dict[str, Any]] | None = None,
    timeout: float = 30.0,
) -> LLMCallResult:
    """
    Small provider interface wrapping Gemini with:
    - explicit timeout
    - one retry with backoff on 429
    - fallback to LLM_FALLBACK_MODEL
    """
    settings = get_settings()
    if not settings.gemini_api_key:
        raise RuntimeError(
            "GEMINI_API_KEY is not configured. Add it to your .env file to chat with Genie."
        )

    models_to_try = [settings.llm_model]
    if settings.llm_fallback_model and settings.llm_fallback_model != settings.llm_model:
        models_to_try.append(settings.llm_fallback_model)

    last_exc: Exception | None = None
    for idx, model_name in enumerate(models_to_try):
        client = _create_chat_model(model_name, settings.gemini_api_key, timeout=timeout)
        runnable = client.bind_tools(tools) if tools else client
        attempts = 2 if idx == 0 else 1
        for attempt in range(attempts):
            try:
                msg = await asyncio.wait_for(runnable.ainvoke(messages), timeout=timeout + 5.0)
                if not isinstance(msg, AIMessage):
                    msg = AIMessage(content=str(msg))
                in_tok, out_tok = _extract_usage(msg)
                return LLMCallResult(
                    message=msg,
                    model_used=model_name,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                )
            except Exception as exc:
                last_exc = exc
                cause = f" | cause={type(exc.__cause__).__name__}: {str(exc.__cause__)[:200]}" if exc.__cause__ else ""
                logger.warning(
                    "LLM call failed (model=%s, attempt=%d): %s: %s%s",
                    model_name,
                    attempt + 1,
                    type(exc).__name__,
                    str(exc)[:400],
                    cause,
                )
                if _is_retryable_error(exc) and attempt == 0 and attempts > 1:
                    await asyncio.sleep(1.5)
                    continue
                break

    raise RuntimeError(f"All LLM calls failed: {last_exc}") from last_exc

