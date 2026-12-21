from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.auth import get_current_user_id
from backend.app.services import search as search_service
from backend.app.services.db import get_session
from backend.app.services.schemas import MenuResult, SearchResult

router = APIRouter(prefix="/api/restaurants", tags=["restaurants"])


@router.get("", response_model=SearchResult)
async def list_restaurants(
    q: str | None = Query(default=None),
    cuisine: str | None = Query(default=None),
    veg: bool = Query(default=False),
    max_price: float | None = Query(default=None, ge=0),
    min_rating: float | None = Query(default=None, ge=0, le=5),
    max_eta: int | None = Query(default=None, ge=1),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    max_spice: int | None = Query(default=None, ge=0, le=5),
    open_now: bool | None = Query(default=None),
    exclude_allergens: str | None = Query(default=None, description="Comma-separated allergens"),
    limit: int = Query(default=10, ge=1, le=10),
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> SearchResult:
    allergens = [a.strip() for a in exclude_allergens.split(",") if a.strip()] if exclude_allergens else None
    return await search_service.search_restaurants(
        session=session,
        user_id=user_id,
        query=q,
        cuisine=cuisine,
        veg_only=veg,
        max_price_rupees=max_price,
        min_rating=min_rating,
        max_eta_min=max_eta,
        min_spice=min_spice,
        max_spice=max_spice,
        exclude_allergens=allergens,
        open_now=open_now,
        limit=limit,
    )


@router.get("/{restaurant_id}/menu", response_model=MenuResult)
async def get_restaurant_menu(
    restaurant_id: str,
    exclude_allergens: str | None = Query(default=None),
    max_price: float | None = Query(default=None, ge=0),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    max_spice: int | None = Query(default=None, ge=0, le=5),
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> MenuResult:
    allergens = [a.strip() for a in exclude_allergens.split(",") if a.strip()] if exclude_allergens else None
    return await search_service.get_menu(
        session=session,
        user_id=user_id,
        restaurant_id=restaurant_id,
        exclude_allergens=allergens,
        max_price_rupees=max_price,
        min_spice=min_spice,
        max_spice=max_spice,
    )

