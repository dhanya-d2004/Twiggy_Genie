from __future__ import annotations

import secrets
from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.services.cart import (
    build_cart_result,
    effective_constraints_for,
    load_cart_bundle,
    load_cart_restaurants,
)
from backend.app.services.config import get_settings, utc_now
from backend.app.services.eta import is_restaurant_open
from backend.app.services.guardrails import check_dish, sanitize_name
from backend.app.services.models import Confirmation
from backend.app.services.schemas import PreviewResult


def generate_confirmation_id() -> str:
    return f"cfm_{secrets.token_urlsafe(18)}"


async def preview_order(session: AsyncSession, user_id: int) -> PreviewResult:
    """
    Validate cart (non-empty, open restaurant, check_dish on every item, max_total)
    and create an expiring confirmation id bound to (user_id, cart_version, price snapshot, address).
    """
    profile, cart, item_pairs, rest = await load_cart_bundle(session, user_id)
    if not item_pairs or rest is None:
        return PreviewResult(
            ok=False,
            error_code="EMPTY_CART",
            message="Your cart is empty.",
            next_step="Add at least one safe dish to your cart before previewing the order.",
        )

    now = utc_now()
    r_map = await load_cart_restaurants(session, item_pairs, rest)
    for r_item in r_map.values():
        if not is_restaurant_open(r_item.is_open, r_item.open_hours, now):
            return PreviewResult(
                ok=False,
                error_code="RESTAURANT_CLOSED",
                message=f"{sanitize_name(r_item.name)} is currently closed ({r_item.open_hours} IST) and cannot accept orders.",
                next_step="Remove items from the closed restaurant or pick an open restaurant instead.",
            )

    constraints = effective_constraints_for(profile, cart)
    for _, dish in item_pairs:
        chk = check_dish(dish, constraints)
        if not chk.allowed:
            return PreviewResult(
                ok=False,
                error_code=chk.error_code,
                message=f"Cart item '{sanitize_name(dish.name)}' blocked: {chk.reason}",
                next_step="Remove the blocked item and choose a safe replacement.",
            )

    cart_view = build_cart_result(profile, cart, item_pairs, rest, restaurants_map=r_map)
    if constraints.max_total_paise is not None and cart_view.total_paise > constraints.max_total_paise:
        return PreviewResult(
            ok=False,
            error_code="BUDGET_EXCEEDED",
            message=(
                f"Cart total ₹{cart_view.total_rupees:.2f} exceeds active cap ₹{constraints.max_total_paise / 100:.2f}."
            ),
            next_step="Remove items or reduce quantity to stay within the budget.",
        )

    settings = get_settings()
    conf_id = generate_confirmation_id()
    expires_at = now + timedelta(seconds=settings.confirm_ttl_seconds)
    high_value = cart_view.total_paise > settings.high_value_threshold_paise

    snapshot = {
        "restaurant_id": cart_view.restaurant_id,
        "restaurant_name": cart_view.restaurant_name,
        "restaurant_ids": sorted(r_map.keys()),
        "address": profile.address,
        "eta_min": cart_view.eta_min,
        "items": [
            {
                "dish_id": item.dish_id,
                "restaurant_id": item.restaurant_id,
                "restaurant_name": item.restaurant_name,
                "name": item.name,
                "qty": item.qty,
                "unit_price_paise": item.unit_price_paise,
            }
            for item in cart_view.items
        ],
    }

    confirmation = Confirmation(
        id=conf_id,
        user_id=user_id,
        cart_version=cart.version,
        snapshot=snapshot,
        total=cart_view.total_paise,
        is_high_value_reconfirm=False,
        parent_confirmation_id=None,
        expires_at=expires_at,
        used_at=None,
    )
    session.add(confirmation)
    await session.commit()

    warnings = list(cart_view.warnings)
    if high_value and not any("High-value" in w for w in warnings):
        warnings.append(
            f"Total ₹{cart_view.total_rupees:.2f} exceeds ₹{settings.high_value_threshold_paise / 100:.0f}. Placing this order requires a second confirmation."
        )

    return PreviewResult(
        ok=True,
        confirmation_id=conf_id,
        restaurant_id=cart_view.restaurant_id,
        restaurant_name=cart_view.restaurant_name,
        items=cart_view.items,
        total_rupees=cart_view.total_rupees,
        total_paise=cart_view.total_paise,
        address=profile.address,
        eta_min=cart_view.eta_min,
        expires_at=expires_at.isoformat(),
        high_value=high_value,
        warnings=warnings,
    )

