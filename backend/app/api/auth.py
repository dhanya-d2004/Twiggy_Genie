from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.mcp.auth import (
    create_user_with_profile,
    find_active_token,
    issue_token,
    revoke_token,
    verify_password_async,
)
from backend.app.services.config import get_settings
from backend.app.services.db import get_session
from backend.app.services.models import ApiToken, Profile, User
from backend.app.services.rate_limit import SlidingWindowRateLimiter
from backend.app.services.schemas import (
    LoginRequest,
    ProfileResponse,
    SignupRequest,
    TokenCreateRequest,
    TokenCreateResponse,
    TokenInfo,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])

SESSION_COOKIE_NAME = "twiggy_token"
_auth_limiter = SlidingWindowRateLimiter(window_seconds=60.0, max_keys=4096)


def _check_auth_rate_limit(request: Request, action: str, max_per_min: int = 20) -> None:
    ip = request.client.host if request.client else "unknown"
    if not _auth_limiter.allow(f"{action}:{ip}", max_per_min):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many authentication attempts. Please wait a minute and try again.",
        )


def extract_raw_token(request: Request) -> str | None:
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        tok = auth_header[7:].strip()
        if tok:
            return tok
    cookie_tok = request.cookies.get(SESSION_COOKIE_NAME)
    if cookie_tok:
        return cookie_tok.strip()
    return None


async def get_current_user_id(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> int:
    raw = extract_raw_token(request)
    if not raw:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")
    token_row = await find_active_token(session, raw)
    if not token_row:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token.")
    return token_row.user_id


def _set_auth_cookie(response: Response, raw_token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_token,
        httponly=True,
        secure=settings.env == "production",
        samesite="lax",
        max_age=settings.token_ttl_days * 24 * 3600,
        path="/",
    )


def _profile_response(user: User, profile: Profile) -> ProfileResponse:
    return ProfileResponse(
        user_id=user.id,
        email=user.email,
        diet=profile.diet,  # type: ignore[arg-type]
        allergens=list(profile.allergens or []),
        budget_rupees=round(profile.budget / 100.0, 2),
        budget_paise=profile.budget,
        city=profile.city,
        address=profile.address,
        lat=profile.lat,
        lng=profile.lng,
        is_eval=user.is_eval,
    )


@router.post("/signup", response_model=ProfileResponse, status_code=status.HTTP_201_CREATED)
async def signup(
    body: SignupRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> ProfileResponse:
    _check_auth_rate_limit(request, "signup", max_per_min=15)
    email_norm = body.email.strip().lower()
    existing = await session.scalar(select(User).where(User.email == email_norm))
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with this email already exists.")

    user, profile = await create_user_with_profile(
        session=session,
        email=email_norm,
        password=body.password,
        diet=body.diet,
        allergens=body.allergens,
        budget_rupees=body.budget,
        city=body.city,
        address=body.address,
        lat=body.lat,
        lng=body.lng,
        is_eval=False,
    )
    raw_token, _ = await issue_token(session, user.id, label="Web session")
    await session.commit()
    _set_auth_cookie(response, raw_token)
    return _profile_response(user, profile)


@router.post("/login", response_model=ProfileResponse)
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> ProfileResponse:
    _check_auth_rate_limit(request, "login", max_per_min=20)
    email_norm = body.email.strip().lower()
    user = await session.scalar(select(User).where(User.email == email_norm))
    if not user or not await verify_password_async(body.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password.")

    profile = await session.scalar(select(Profile).where(Profile.user_id == user.id))
    if not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User profile not found.")

    raw_token, _ = await issue_token(session, user.id, label="Web session")
    await session.commit()
    _set_auth_cookie(response, raw_token)
    return _profile_response(user, profile)


@router.post("/logout")
async def logout(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> dict[str, bool]:
    raw = extract_raw_token(request)
    if raw:
        tok = await find_active_token(session, raw)
        if tok:
            await revoke_token(session, tok.user_id, raw_token=raw)
            await session.commit()
    response.delete_cookie(SESSION_COOKIE_NAME, path="/")
    return {"ok": True}


@router.get("/me", response_model=ProfileResponse)
async def me(
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> ProfileResponse:
    user = await session.scalar(select(User).where(User.id == user_id))
    profile = await session.scalar(select(Profile).where(Profile.user_id == user_id))
    if not user or not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    return _profile_response(user, profile)


@router.get("/tokens", response_model=list[TokenInfo])
async def list_tokens(
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> list[TokenInfo]:
    rows = (
        await session.scalars(
            select(ApiToken).where(ApiToken.user_id == user_id).order_by(ApiToken.created_at.desc())
        )
    ).all()
    return [
        TokenInfo(
            id=r.id,
            label=r.label,
            created_at=r.created_at,
            expires_at=r.expires_at,
            revoked_at=r.revoked_at,
        )
        for r in rows
    ]


@router.post("/tokens", response_model=TokenCreateResponse, status_code=status.HTTP_201_CREATED)
async def create_mcp_token(
    body: TokenCreateRequest,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> TokenCreateResponse:
    raw, row = await issue_token(session, user_id, label=body.label, ttl_days=body.ttl_days)
    await session.commit()
    return TokenCreateResponse(
        id=row.id,
        label=row.label,
        token=raw,
        expires_at=row.expires_at,
    )


@router.delete("/tokens/{token_id}")
async def delete_mcp_token(
    token_id: int,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> dict[str, bool]:
    ok = await revoke_token(session, user_id, token_id=token_id)
    if not ok:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Token not found or already revoked.")
    await session.commit()
    return {"ok": True}

