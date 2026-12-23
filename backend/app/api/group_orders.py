from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.auth import get_current_user_id
from backend.app.services import group_orders as group_service
from backend.app.services.db import get_session
from backend.app.services.rate_limit import SlidingWindowRateLimiter

router = APIRouter(prefix="/api/group-orders", tags=["group-orders"])
_public_limiter = SlidingWindowRateLimiter(window_seconds=60.0, max_keys=4096)


class CreateGroupRequest(BaseModel):
    title: str = Field(default="Team Lunch", min_length=1, max_length=80)


class AddGroupItemRequest(BaseModel):
    guest_name: str = Field(min_length=1, max_length=40)
    dish_id: str = Field(min_length=1, max_length=32)
    qty: int = Field(default=1, ge=1, le=20)


def _rate_check(request: Request, action: str, max_per_min: int = 60) -> None:
    ip = request.client.host if request.client else "unknown"
    if not _public_limiter.allow(f"{action}:{ip}", max_per_min):
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Too many requests.")


# ---------- Host endpoints (authenticated) ----------

@router.post("", status_code=status.HTTP_201_CREATED)
async def create_group(
    body: CreateGroupRequest,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
):
    return await group_service.create_group_order(session, user_id, body.title)


@router.get("")
async def list_groups(
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
):
    return await group_service.list_host_group_orders(session, user_id)


@router.post("/{group_id}/merge")
async def merge_group(
    group_id: str,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
):
    res = await group_service.merge_group_to_host_cart(session, user_id, group_id)
    if not res.get("ok"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=res)
    return res


@router.post("/{group_id}/cancel")
async def cancel_group(
    group_id: str,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
):
    res = await group_service.cancel_group_order(session, user_id, group_id)
    if not res.get("ok"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=res)
    return res


# ---------- Public share-link endpoints (friends add items without login) ----------

@router.get("/share/{share_token}")
async def get_shared_group(
    share_token: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    _rate_check(request, "grp_get", max_per_min=90)
    res = await group_service.get_group_by_token(session, share_token)
    if not res.get("ok"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=res)
    return res


@router.get("/share/{share_token}/menu")
async def browse_shared_group_menu(
    share_token: str,
    request: Request,
    q: str | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=60),
    session: AsyncSession = Depends(get_session),
):
    _rate_check(request, "grp_menu", max_per_min=60)
    res = await group_service.browse_group_menu(session, share_token, query=q, limit=limit)
    if not res.get("ok"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=res)
    return res


@router.post("/share/{share_token}/items")
async def add_shared_group_item(
    share_token: str,
    body: AddGroupItemRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    _rate_check(request, "grp_add", max_per_min=45)
    res = await group_service.add_group_item(session, share_token, body.guest_name, body.dish_id, body.qty)
    if not res.get("ok"):
        code = status.HTTP_404_NOT_FOUND if res.get("error_code") == "GROUP_NOT_FOUND" else status.HTTP_400_BAD_REQUEST
        raise HTTPException(status_code=code, detail=res)
    return res


@router.delete("/share/{share_token}/items/{item_id}")
async def remove_shared_group_item(
    share_token: str,
    item_id: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    _rate_check(request, "grp_del", max_per_min=45)
    res = await group_service.remove_group_item(session, share_token, item_id)
    if not res.get("ok"):
        code = status.HTTP_404_NOT_FOUND if res.get("error_code") in {"GROUP_NOT_FOUND", "ITEM_NOT_FOUND"} else status.HTTP_400_BAD_REQUEST
        raise HTTPException(status_code=code, detail=res)
    return res
