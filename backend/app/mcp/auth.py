from __future__ import annotations

import asyncio
import hashlib
import secrets
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.services.config import city_coords, get_settings, normalize_city, utc_now
from backend.app.services.guardrails import normalize_allergens
from backend.app.services.models import ApiToken, Profile, User

_ph = PasswordHasher()


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _ph.verify(password_hash, password)
    except VerifyMismatchError:
        return False
    except Exception:
        return False


async def hash_password_async(password: str) -> str:
    """Run CPU-intensive Argon2 hashing in a worker thread to keep the event loop responsive."""
    return await asyncio.to_thread(hash_password, password)


async def verify_password_async(password: str, password_hash: str) -> bool:
    """Run CPU-intensive Argon2 verification in a worker thread to keep the event loop responsive."""
    return await asyncio.to_thread(verify_password, password, password_hash)


def generate_raw_token() -> str:
    """32 cryptographically random bytes encoded URL-safe."""
    return secrets.token_urlsafe(32)


def sha256_hex(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


async def issue_token(
    session: AsyncSession,
    user_id: int,
    label: str | None = None,
    ttl_days: int | None = None,
) -> tuple[str, ApiToken]:
    settings = get_settings()
    days = ttl_days if ttl_days is not None else settings.token_ttl_days
    raw = generate_raw_token()
    token_row = ApiToken(
        token_hash=sha256_hex(raw),
        user_id=user_id,
        label=label,
        expires_at=utc_now() + timedelta(days=days),
        revoked_at=None,
    )
    session.add(token_row)
    await session.flush()
    return raw, token_row


async def find_active_token(session: AsyncSession, raw_token: str) -> ApiToken | None:
    if not raw_token:
        return None
    h = sha256_hex(raw_token.strip())
    now = utc_now()
    stmt = select(ApiToken).where(
        ApiToken.token_hash == h,
        ApiToken.revoked_at.is_(None),
        ApiToken.expires_at > now,
    )
    return await session.scalar(stmt)


async def revoke_token(session: AsyncSession, user_id: int, token_id: int | None = None, raw_token: str | None = None) -> bool:
    if token_id is not None:
        stmt = select(ApiToken).where(ApiToken.id == token_id, ApiToken.user_id == user_id, ApiToken.revoked_at.is_(None))
    elif raw_token:
        h = sha256_hex(raw_token.strip())
        stmt = select(ApiToken).where(ApiToken.token_hash == h, ApiToken.user_id == user_id, ApiToken.revoked_at.is_(None))
    else:
        return False
    row = await session.scalar(stmt)
    if not row:
        return False
    row.revoked_at = utc_now()
    await session.flush()
    return True


async def create_user_with_profile(
    session: AsyncSession,
    email: str,
    password: str,
    diet: str = "veg",
    allergens: list[str] | None = None,
    budget_rupees: int = 500,
    city: str = "Bengaluru",
    address: str | None = None,
    lat: float | None = None,
    lng: float | None = None,
    is_eval: bool = False,
) -> tuple[User, Profile]:
    canon_city = normalize_city(city)
    default_lat, default_lng = city_coords(canon_city)
    user = User(
        email=email.strip().lower(),
        password_hash=await hash_password_async(password),
        is_eval=is_eval,
    )
    session.add(user)
    await session.flush()

    profile = Profile(
        user_id=user.id,
        diet=diet.strip().lower(),
        allergens=normalize_allergens(allergens or []),
        budget=int(max(0, budget_rupees) * 100),
        city=canon_city,
        address=(address or f"City Centre, {canon_city}").strip(),
        lat=lat if lat is not None else default_lat,
        lng=lng if lng is not None else default_lng,
    )
    session.add(profile)
    await session.flush()
    return user, profile

