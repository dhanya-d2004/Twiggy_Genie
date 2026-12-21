from __future__ import annotations

import secrets
import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.mcp.auth import create_user_with_profile, issue_token
from backend.app.services.config import get_settings
from backend.app.services.db import get_session
from backend.app.services.schemas import EvalTokenRequest, EvalTokenResponse

router = APIRouter(prefix="/api/eval", tags=["eval"])

# Simple sliding-window rate limiter per client IP (unauthenticated eval contract endpoint)
_buckets: dict[str, deque[float]] = defaultdict(deque)


def _check_rate_limit(client_ip: str) -> None:
    limit = get_settings().eval_rate_limit_per_min
    now = time.monotonic()
    q = _buckets[client_ip]
    while q and (now - q[0]) > 60.0:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Eval token rate limit exceeded. Try again shortly.",
        )
    q.append(now)


@router.post("/token", response_model=EvalTokenResponse)
async def create_eval_token(
    body: EvalTokenRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> EvalTokenResponse:
    """
    Required automated test contract:
    Creates a fresh is_eval user with the supplied profile and returns {"token": "..."}
    usable as Authorization: Bearer <token> for both /mcp and REST APIs.
    """
    client_ip = request.client.host if request.client else "unknown"
    _check_rate_limit(client_ip)

    suffix = secrets.token_hex(8)
    email = f"eval_{suffix}@twiggy.local"
    random_pw = secrets.token_urlsafe(24)

    user, _ = await create_user_with_profile(
        session=session,
        email=email,
        password=random_pw,
        diet=body.diet,
        allergens=body.allergens,
        budget_rupees=body.budget,
        city=body.city,
        address=body.address,
        is_eval=True,
    )
    raw_token, _ = await issue_token(session, user.id, label="Eval token", ttl_days=7)
    await session.commit()
    return EvalTokenResponse(token=raw_token)

