from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.auth import _profile_response, get_current_user_id
from backend.app.services.config import city_coords, normalize_city
from backend.app.services.db import get_session
from backend.app.services.guardrails import normalize_allergens
from backend.app.services.models import Profile, User
from backend.app.services.schemas import ProfileResponse, ProfileUpdateRequest

router = APIRouter(prefix="/api/profile", tags=["profile"])


@router.get("", response_model=ProfileResponse)
async def get_profile(
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> ProfileResponse:
    user = await session.scalar(select(User).where(User.id == user_id))
    profile = await session.scalar(select(Profile).where(Profile.user_id == user_id))
    if not user or not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Profile not found.")
    return _profile_response(user, profile)


@router.put("", response_model=ProfileResponse)
async def update_profile(
    body: ProfileUpdateRequest,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> ProfileResponse:
    user = await session.scalar(select(User).where(User.id == user_id))
    profile = await session.scalar(select(Profile).where(Profile.user_id == user_id))
    if not user or not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Profile not found.")

    if body.diet is not None:
        profile.diet = body.diet
    if body.allergens is not None:
        profile.allergens = normalize_allergens(body.allergens)
    if body.budget is not None:
        profile.budget = int(max(0, body.budget) * 100)
    if body.city is not None:
        canon_city = normalize_city(body.city)
        if canon_city != profile.city:
            profile.city = canon_city
            if body.lat is None or body.lng is None:
                c_lat, c_lng = city_coords(canon_city)
                profile.lat = c_lat
                profile.lng = c_lng
    if body.address is not None:
        profile.address = body.address.strip()
    if body.lat is not None:
        profile.lat = body.lat
    if body.lng is not None:
        profile.lng = body.lng

    await session.commit()
    return _profile_response(user, profile)

