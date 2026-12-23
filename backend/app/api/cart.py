from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.auth import get_current_user_id
from backend.app.services import cart as cart_service
from backend.app.services.db import get_session
from backend.app.services.schemas import CartItemInput, CartResult

router = APIRouter(prefix="/api/cart", tags=["cart"])


@router.get("/items", response_model=CartResult)
async def get_cart_items(
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> CartResult:
    return await cart_service.view_cart(session, user_id)


@router.post("/items", response_model=CartResult)
async def modify_cart_item(
    body: CartItemInput,
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> CartResult:
    result = await cart_service.add_to_cart(
        session=session,
        user_id=user_id,
        dish_id=body.dish_id,
        quantity=body.quantity,
        mode=body.mode,
        exclude_allergens=body.exclude_allergens,
        diet=body.diet,
        max_total_rupees=body.max_total_rupees,
        replace_cart=body.replace_cart,
        confirm_multi_restaurant=body.confirm_multi_restaurant,
    )
    if not result.ok:
        code_map = {
            "DISH_NOT_FOUND": status.HTTP_404_NOT_FOUND,
            "RESTAURANT_NOT_FOUND": status.HTTP_404_NOT_FOUND,
            "DIFFERENT_RESTAURANT": status.HTTP_409_CONFLICT,
            "RESTAURANT_CLOSED": status.HTTP_409_CONFLICT,
        }
        raise HTTPException(
            status_code=code_map.get(result.error_code or "", status.HTTP_400_BAD_REQUEST),
            detail=result.model_dump(),
        )
    return result


@router.delete("/items", response_model=CartResult)
async def clear_cart_items(
    user_id: int = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> CartResult:
    return await cart_service.clear_cart(session, user_id)

