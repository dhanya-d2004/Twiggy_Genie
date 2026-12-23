from __future__ import annotations

import secrets
from datetime import timedelta
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.services import cart as cart_service
from backend.app.services.config import utc_now
from backend.app.services.eta import is_restaurant_open
from backend.app.services.guardrails import (
    build_constraints,
    check_dish,
    sanitize_name,
)
from backend.app.services.models import Dish, GroupOrder, GroupOrderItem, Profile, Restaurant
from backend.app.services.schemas import CartResult

GROUP_TTL_HOURS = 6


async def _serialize_group(session: AsyncSession, group: GroupOrder, include_share_token: bool = False) -> dict[str, Any]:
    host_profile = await session.scalar(select(Profile).where(Profile.user_id == group.host_user_id))
    rows = (
        await session.execute(
            select(GroupOrderItem, Dish, Restaurant)
            .join(Dish, Dish.id == GroupOrderItem.dish_id)
            .join(Restaurant, Restaurant.id == Dish.restaurant_id)
            .where(GroupOrderItem.group_order_id == group.id)
            .order_by(GroupOrderItem.id.asc())
        )
    ).all()

    items: list[dict[str, Any]] = []
    by_guest: dict[str, dict[str, Any]] = {}
    total_paise = 0

    for gi, dish, rest in rows:
        line_paise = dish.price * gi.qty
        total_paise += line_paise
        rest_name = sanitize_name(rest.name, max_len=80)
        dish_name = sanitize_name(dish.name, max_len=80)
        entry = {
            "id": gi.id,
            "guest_name": gi.guest_name,
            "dish_id": dish.id,
            "dish_name": dish_name,
            "restaurant_id": rest.id,
            "restaurant_name": rest_name,
            "qty": gi.qty,
            "unit_price_paise": dish.price,
            "unit_price_rupees": round(dish.price / 100.0, 2),
            "line_total_paise": line_paise,
            "line_total_rupees": round(line_paise / 100.0, 2),
            "veg": dish.veg,
            "jain": dish.jain,
            "spice": dish.spice,
        }
        items.append(entry)
        g_bucket = by_guest.setdefault(
            gi.guest_name,
            {"guest_name": gi.guest_name, "items": [], "subtotal_paise": 0, "subtotal_rupees": 0.0},
        )
        g_bucket["items"].append(entry)
        g_bucket["subtotal_paise"] += line_paise
        g_bucket["subtotal_rupees"] = round(g_bucket["subtotal_paise"] / 100.0, 2)

    expired = group.expires_at <= utc_now()
    out: dict[str, Any] = {
        "ok": True,
        "group_id": group.id,
        "title": sanitize_name(group.title, max_len=80),
        "city": group.city,
        "status": "EXPIRED" if (group.status == "OPEN" and expired) else group.status,
        "host_diet": host_profile.diet if host_profile else "veg",
        "host_allergens": list(host_profile.allergens or []) if host_profile else [],
        "expires_at": group.expires_at.isoformat(),
        "created_at": group.created_at.isoformat() if group.created_at else None,
        "item_count": sum(i["qty"] for i in items),
        "total_paise": total_paise,
        "total_rupees": round(total_paise / 100.0, 2),
        "items": items,
        "by_guest": list(by_guest.values()),
    }
    if include_share_token:
        out["share_token"] = group.share_token
        out["share_path"] = f"/group/{group.share_token}"
    return out


async def create_group_order(session: AsyncSession, host_user_id: int, title: str = "Group Order") -> dict[str, Any]:
    profile = await session.scalar(select(Profile).where(Profile.user_id == host_user_id))
    city = profile.city if profile else "Bengaluru"
    now = utc_now()
    group = GroupOrder(
        id=f"GRP-{secrets.token_hex(3).upper()}",
        host_user_id=host_user_id,
        share_token=secrets.token_urlsafe(16),
        title=sanitize_name(title or "Group Order", max_len=80) or "Group Order",
        city=city,
        status="OPEN",
        expires_at=now + timedelta(hours=GROUP_TTL_HOURS),
    )
    session.add(group)
    await session.commit()
    return await _serialize_group(session, group, include_share_token=True)


async def list_host_group_orders(session: AsyncSession, host_user_id: int) -> list[dict[str, Any]]:
    groups = (
        await session.scalars(
            select(GroupOrder)
            .where(GroupOrder.host_user_id == host_user_id)
            .order_by(GroupOrder.created_at.desc())
            .limit(20)
        )
    ).all()
    return [await _serialize_group(session, g, include_share_token=True) for g in groups]


async def get_group_by_token(session: AsyncSession, share_token: str) -> dict[str, Any]:
    group = await session.scalar(select(GroupOrder).where(GroupOrder.share_token == share_token.strip()))
    if not group:
        return {"ok": False, "error_code": "GROUP_NOT_FOUND", "message": "Group order link is invalid."}
    return await _serialize_group(session, group, include_share_token=False)


async def browse_group_menu(
    session: AsyncSession,
    share_token: str,
    query: str | None = None,
    limit: int = 30,
) -> dict[str, Any]:
    """
    Public menu browser for friends joining a group order.
    Enforces host's diet & allergen rules and never exposes restaurant descriptions.
    """
    group = await session.scalar(select(GroupOrder).where(GroupOrder.share_token == share_token.strip()))
    if not group:
        return {"ok": False, "error_code": "GROUP_NOT_FOUND", "message": "Group order link is invalid."}

    host_profile = await session.scalar(select(Profile).where(Profile.user_id == group.host_user_id))
    constraints = build_constraints(
        profile_diet=host_profile.diet if host_profile else "veg",
        profile_allergens=list(host_profile.allergens or []) if host_profile else [],
    )
    now = utc_now()

    rows = (
        await session.execute(
            select(Dish, Restaurant)
            .join(Restaurant, Restaurant.id == Dish.restaurant_id)
            .where(Restaurant.city.ilike(group.city))
            .order_by(Dish.rating.desc(), Dish.price.asc())
        )
    ).all()

    q_lower = (query or "").strip().lower()
    dishes_out: list[dict[str, Any]] = []
    for dish, rest in rows:
        if not is_restaurant_open(rest.is_open, rest.open_hours, now):
            continue
        if not check_dish(dish, constraints).allowed:
            continue
        r_name = sanitize_name(rest.name, max_len=80)
        d_name = sanitize_name(dish.name, max_len=80)
        if q_lower and q_lower not in d_name.lower() and q_lower not in r_name.lower():
            continue
        dishes_out.append(
            {
                "dish_id": dish.id,
                "name": d_name,
                "restaurant_id": rest.id,
                "restaurant_name": r_name,
                "cuisines": list(rest.cuisines or []),
                "price_paise": dish.price,
                "price_rupees": round(dish.price / 100.0, 2),
                "veg": dish.veg,
                "jain": dish.jain,
                "spice": dish.spice,
                "prep_min": dish.prep_min,
                "rating": round(float(dish.rating), 1),
            }
        )
        if len(dishes_out) >= max(1, min(limit, 60)):
            break

    return {
        "ok": True,
        "city": group.city,
        "dishes": dishes_out,
        "constraints": constraints.to_dict(),
    }


async def add_group_item(
    session: AsyncSession,
    share_token: str,
    guest_name: str,
    dish_id: str,
    qty: int = 1,
) -> dict[str, Any]:
    clean_guest = sanitize_name(guest_name, max_len=40)
    if not clean_guest:
        return {"ok": False, "error_code": "INVALID_GUEST_NAME", "message": "Please enter your name."}
    if qty < 1 or qty > 20:
        return {"ok": False, "error_code": "INVALID_QUANTITY", "message": "Quantity must be between 1 and 20."}

    group = await session.scalar(
        select(GroupOrder).where(GroupOrder.share_token == share_token.strip()).with_for_update()
    )
    if not group:
        return {"ok": False, "error_code": "GROUP_NOT_FOUND", "message": "Group order link is invalid."}
    if group.status != "OPEN" or group.expires_at <= utc_now():
        return {"ok": False, "error_code": "GROUP_CLOSED", "message": "This group order is no longer accepting items."}

    dish = await session.scalar(select(Dish).where(Dish.id == dish_id.strip()))
    if not dish:
        return {"ok": False, "error_code": "DISH_NOT_FOUND", "message": f"Dish '{dish_id}' not found."}
    rest = await session.scalar(select(Restaurant).where(Restaurant.id == dish.restaurant_id))
    if not rest or not is_restaurant_open(rest.is_open, rest.open_hours, utc_now()):
        return {
            "ok": False,
            "error_code": "RESTAURANT_CLOSED",
            "message": f"{sanitize_name(rest.name) if rest else 'Restaurant'} is currently closed.",
        }

    # Enforce host's diet & allergen guardrails on every friend's addition (fail closed!)
    host_profile = await session.scalar(select(Profile).where(Profile.user_id == group.host_user_id))
    constraints = build_constraints(
        profile_diet=host_profile.diet if host_profile else "veg",
        profile_allergens=list(host_profile.allergens or []) if host_profile else [],
    )
    chk = check_dish(dish, constraints)
    if not chk.allowed:
        return {"ok": False, "error_code": chk.error_code, "message": chk.reason}

    existing = await session.scalar(
        select(GroupOrderItem).where(
            GroupOrderItem.group_order_id == group.id,
            GroupOrderItem.guest_name == clean_guest,
            GroupOrderItem.dish_id == dish.id,
        )
    )
    if existing:
        existing.qty = min(20, existing.qty + qty)
    else:
        session.add(
            GroupOrderItem(
                group_order_id=group.id,
                guest_name=clean_guest,
                dish_id=dish.id,
                qty=qty,
            )
        )
    await session.commit()
    return await _serialize_group(session, group, include_share_token=False)


async def remove_group_item(session: AsyncSession, share_token: str, item_id: int) -> dict[str, Any]:
    group = await session.scalar(
        select(GroupOrder).where(GroupOrder.share_token == share_token.strip()).with_for_update()
    )
    if not group:
        return {"ok": False, "error_code": "GROUP_NOT_FOUND", "message": "Group order link is invalid."}
    if group.status != "OPEN" or group.expires_at <= utc_now():
        return {"ok": False, "error_code": "GROUP_CLOSED", "message": "This group order is closed."}

    item = await session.scalar(
        select(GroupOrderItem).where(GroupOrderItem.id == item_id, GroupOrderItem.group_order_id == group.id)
    )
    if not item:
        return {"ok": False, "error_code": "ITEM_NOT_FOUND", "message": "Item not found."}
    await session.delete(item)
    await session.commit()
    return await _serialize_group(session, group, include_share_token=False)


async def merge_group_to_host_cart(
    session: AsyncSession,
    host_user_id: int,
    group_id: str,
) -> dict[str, Any]:
    """
    Atomically claim a group order (OPEN -> MERGED) and sync all its items into the host's
    guarded cart. Using an atomic SQL claim prevents double-clicks / concurrent requests
    from merging the same group twice, and `mode='set'` ensures each group dish lands at
    its exact aggregated group quantity rather than inflating existing quantities.
    """
    gid = group_id.strip()
    claim = await session.execute(
        text(
            """
            UPDATE group_orders
            SET status = 'MERGED'
            WHERE id = :gid
              AND host_user_id = :uid
              AND status = 'OPEN'
            RETURNING id
            """
        ),
        {"gid": gid, "uid": host_user_id},
    )
    if claim.first() is None:
        await session.rollback()
        existing = await session.scalar(
            select(GroupOrder).where(GroupOrder.id == gid, GroupOrder.host_user_id == host_user_id)
        )
        if not existing:
            return {"ok": False, "error_code": "GROUP_NOT_FOUND", "message": "Group order not found."}
        return {"ok": False, "error_code": "GROUP_CLOSED", "message": f"Group order is already {existing.status}."}

    items = (
        await session.scalars(select(GroupOrderItem).where(GroupOrderItem.group_order_id == gid))
    ).all()
    if not items:
        await session.execute(
            text("UPDATE group_orders SET status = 'OPEN' WHERE id = :gid AND host_user_id = :uid"),
            {"gid": gid, "uid": host_user_id},
        )
        await session.commit()
        return {"ok": False, "error_code": "EMPTY_GROUP", "message": "No items have been added to this group order yet."}

    # Commit the atomic claim before invoking cart_service.add_to_cart (which manages its own commits)
    qty_by_dish: dict[str, int] = {}
    for gi in items:
        qty_by_dish[gi.dish_id] = qty_by_dish.get(gi.dish_id, 0) + gi.qty
    await session.commit()

    last_cart: CartResult | None = None
    skipped: list[dict[str, str]] = []
    for dish_id, qty in qty_by_dish.items():
        res = await cart_service.add_to_cart(
            session=session,
            user_id=host_user_id,
            dish_id=dish_id,
            quantity=min(50, qty),
            mode="set",
            confirm_multi_restaurant=True,
        )
        if res.ok:
            last_cart = res
        else:
            skipped.append({"dish_id": dish_id, "error_code": res.error_code or "BLOCKED", "message": res.message or ""})

    # If every single item was blocked/closed, revert status back to OPEN so host can edit/retry
    if last_cart is None:
        await session.execute(
            text("UPDATE group_orders SET status = 'OPEN' WHERE id = :gid AND host_user_id = :uid"),
            {"gid": gid, "uid": host_user_id},
        )
        await session.commit()

    cart_view = last_cart or await cart_service.view_cart(session, host_user_id)
    return {
        "ok": last_cart is not None,
        "group_id": gid,
        "cart": cart_view.model_dump(),
        "skipped": skipped,
        "message": (
            f"Merged {len(qty_by_dish) - len(skipped)} dish(es) into your cart."
            + (f" Skipped {len(skipped)} blocked item(s)." if skipped else "")
        ),
    }


async def cancel_group_order(session: AsyncSession, host_user_id: int, group_id: str) -> dict[str, Any]:
    group = await session.scalar(
        select(GroupOrder)
        .where(GroupOrder.id == group_id.strip(), GroupOrder.host_user_id == host_user_id)
        .with_for_update()
    )
    if not group:
        return {"ok": False, "error_code": "GROUP_NOT_FOUND", "message": "Group order not found."}
    if group.status != "OPEN":
        return {"ok": False, "error_code": "GROUP_CLOSED", "message": f"Group order is already {group.status}."}
    group.status = "CANCELLED"
    await session.commit()
    return await _serialize_group(session, group, include_share_token=True)
