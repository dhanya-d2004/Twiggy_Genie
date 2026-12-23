from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.services.config import get_settings, utc_now
from backend.app.services.eta import calculate_eta_minutes, is_restaurant_open
from backend.app.services.guardrails import (
    EffectiveConstraints,
    build_constraints,
    check_dish,
    merge_allergens,
    merge_diets,
    merge_max_total,
    normalize_allergens,
    sanitize_name,
)
from backend.app.services.models import Cart, CartItem, Dish, Profile, Restaurant
from backend.app.services.schemas import CartItemOut, CartResult


async def get_or_create_cart(session: AsyncSession, user_id: int) -> Cart:
    cart = await session.scalar(select(Cart).where(Cart.user_id == user_id))
    if cart is None:
        cart = Cart(
            user_id=user_id,
            restaurant_id=None,
            extra_allergens=[],
            diet_override=None,
            max_total=None,
            version=1,
        )
        session.add(cart)
        await session.flush()
    return cart


async def load_cart_bundle(
    session: AsyncSession,
    user_id: int,
    for_update: bool = False,
) -> tuple[Profile, Cart, list[tuple[CartItem, Dish]], Restaurant | None]:
    profile = await session.scalar(select(Profile).where(Profile.user_id == user_id))
    if not profile:
        raise ValueError(f"Profile not found for user_id={user_id}")
    if for_update:
        cart = await session.scalar(select(Cart).where(Cart.user_id == user_id).with_for_update())
        if cart is None:
            cart = await get_or_create_cart(session, user_id)
    else:
        cart = await get_or_create_cart(session, user_id)
    rows = (
        await session.execute(
            select(CartItem, Dish)
            .join(Dish, Dish.id == CartItem.dish_id)
            .where(CartItem.cart_id == cart.id)
            .order_by(CartItem.id.asc())
        )
    ).all()
    rest: Restaurant | None = None
    if cart.restaurant_id:
        rest = await session.scalar(select(Restaurant).where(Restaurant.id == cart.restaurant_id))
    return profile, cart, [(r[0], r[1]) for r in rows], rest


def effective_constraints_for(profile: Profile, cart: Cart) -> EffectiveConstraints:
    return build_constraints(
        profile_diet=profile.diet,
        profile_allergens=profile.allergens,
        profile_budget_paise=profile.budget,
        cart_diet_override=cart.diet_override,
        cart_extra_allergens=cart.extra_allergens,
        cart_max_total_paise=cart.max_total,
    )


async def load_cart_restaurants(
    session: AsyncSession,
    item_pairs: list[tuple[CartItem, Dish]],
    fallback_rest: Restaurant | None = None,
) -> dict[str, Restaurant]:
    """Load all distinct Restaurant rows referenced by items in the cart."""
    rest_ids = {dish.restaurant_id for _, dish in item_pairs}
    rest_map: dict[str, Restaurant] = {}
    if fallback_rest is not None and fallback_rest.id in rest_ids:
        rest_map[fallback_rest.id] = fallback_rest
    missing = [rid for rid in rest_ids if rid not in rest_map]
    if missing:
        rows = (await session.scalars(select(Restaurant).where(Restaurant.id.in_(missing)))).all()
        for r in rows:
            rest_map[r.id] = r
    return rest_map


def build_cart_result(
    profile: Profile,
    cart: Cart,
    item_pairs: list[tuple[CartItem, Dish]],
    rest: Restaurant | None,
    warnings: list[str] | None = None,
    restaurants_map: dict[str, Restaurant] | None = None,
) -> CartResult:
    now = utc_now()
    r_map: dict[str, Restaurant] = dict(restaurants_map or {})
    if rest is not None and rest.id not in r_map:
        r_map[rest.id] = rest

    items_out: list[CartItemOut] = []
    total_paise = 0
    max_eta_min: int | None = None
    distinct_rest_ids: list[str] = []
    closed_names: list[str] = []

    for ci, dish in item_pairs:
        line_paise = dish.price * ci.qty
        total_paise += line_paise
        d_rest = r_map.get(dish.restaurant_id) or rest
        d_rest_name = sanitize_name(d_rest.name, max_len=80) if d_rest is not None else dish.restaurant_id
        if dish.restaurant_id not in distinct_rest_ids:
            distinct_rest_ids.append(dish.restaurant_id)
            if d_rest is not None and not is_restaurant_open(d_rest.is_open, d_rest.open_hours, now):
                closed_names.append(f"{d_rest_name} ({d_rest.open_hours} IST)")
        if d_rest is not None:
            d_eta = calculate_eta_minutes(dish.prep_min, d_rest.lat, d_rest.lng, profile.lat, profile.lng)
            if max_eta_min is None or d_eta > max_eta_min:
                max_eta_min = d_eta

        items_out.append(
            CartItemOut(
                dish_id=dish.id,
                restaurant_id=dish.restaurant_id,
                restaurant_name=d_rest_name,
                name=sanitize_name(dish.name, max_len=80),
                qty=ci.qty,
                unit_price_rupees=round(dish.price / 100.0, 2),
                unit_price_paise=dish.price,
                line_total_rupees=round(line_paise / 100.0, 2),
                line_total_paise=line_paise,
                veg=dish.veg,
                contains_egg=dish.contains_egg,
                jain=dish.jain,
                spice=dish.spice,
                allergens=list(dish.allergens or []),
                prep_min=dish.prep_min,
            )
        )

    is_multi = len(distinct_rest_ids) > 1
    r_open = not bool(closed_names)
    eta_min = max_eta_min if items_out else None

    if not items_out:
        out_rest_id = None
        out_rest_name = None
    elif is_multi:
        out_rest_id = rest.id if rest else distinct_rest_ids[0]
        out_rest_name = f"Multiple restaurants ({len(distinct_rest_ids)})"
    else:
        single = r_map.get(distinct_rest_ids[0]) or rest
        out_rest_id = single.id if single else distinct_rest_ids[0]
        out_rest_name = sanitize_name(single.name, max_len=80) if single else distinct_rest_ids[0]

    constraints = effective_constraints_for(profile, cart)
    out_warnings = list(warnings or [])
    if is_multi:
        names = [sanitize_name(r_map[rid].name, max_len=80) if rid in r_map else rid for rid in distinct_rest_ids]
        out_warnings.append(f"Cart contains items from multiple restaurants: {', '.join(names)}.")
    for cname in closed_names:
        out_warnings.append(f"{cname} is currently closed.")
    if total_paise > get_settings().high_value_threshold_paise:
        out_warnings.append(
            f"High-value order above ₹{get_settings().high_value_threshold_paise // 100}: requires a second explicit confirmation."
        )
    if constraints.max_total_paise is not None and total_paise > constraints.max_total_paise:
        out_warnings.append(
            f"Cart total ₹{total_paise / 100:.2f} exceeds active limit ₹{constraints.max_total_paise / 100:.2f}."
        )

    return CartResult(
        ok=True,
        restaurant_id=out_rest_id,
        restaurant_name=out_rest_name,
        restaurant_is_open=r_open,
        items=items_out,
        total_rupees=round(total_paise / 100.0, 2),
        total_paise=total_paise,
        eta_min=eta_min,
        version=cart.version,
        active_constraints=constraints.to_dict(),
        warnings=out_warnings,
    )


async def view_cart(session: AsyncSession, user_id: int) -> CartResult:
    profile, cart, item_pairs, rest = await load_cart_bundle(session, user_id)
    r_map = await load_cart_restaurants(session, item_pairs, rest)
    return build_cart_result(profile, cart, item_pairs, rest, restaurants_map=r_map)


async def update_cart_constraints(
    session: AsyncSession,
    user_id: int,
    extra_allergens: list[str] | None = None,
    diet_override: str | None = None,
    max_total_rupees: float | None = None,
) -> CartResult:
    """Persist stricter constraints on the cart so later turns can never forget them."""
    profile, cart, item_pairs, rest = await load_cart_bundle(session, user_id)
    changed = False
    if extra_allergens:
        merged = merge_allergens(cart.extra_allergens, extra_allergens)
        if merged != list(cart.extra_allergens or []):
            cart.extra_allergens = merged
            changed = True
    if diet_override:
        merged_diet = merge_diets(cart.diet_override or profile.diet, diet_override)
        if merged_diet != profile.diet and merged_diet != cart.diet_override:
            cart.diet_override = merged_diet
            changed = True
    if max_total_rupees is not None:
        cand_paise = int(round(max_total_rupees * 100))
        merged_max = merge_max_total(cart.max_total, cand_paise)
        if merged_max != cart.max_total:
            cart.max_total = merged_max
            changed = True
    if changed:
        cart.version += 1
        await session.commit()
    return build_cart_result(profile, cart, item_pairs, rest)


async def clear_cart(session: AsyncSession, user_id: int) -> CartResult:
    profile, cart, _, _ = await load_cart_bundle(session, user_id)
    await session.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
    cart.restaurant_id = None
    cart.version += 1
    await session.commit()
    return build_cart_result(profile, cart, [], None)


async def add_to_cart(
    session: AsyncSession,
    user_id: int,
    dish_id: str,
    quantity: int,
    mode: str = "add",
    exclude_allergens: list[str] | None = None,
    diet: str | None = None,
    max_total_rupees: float | None = None,
    replace_cart: bool = False,
    confirm_multi_restaurant: bool = False,
) -> CartResult:
    """
    Mutate cart through a single guarded code path.
    - mode="set" with quantity=0 removes the item.
    - Closed restaurants are rejected.
    - Adding from another restaurant returns a DIFFERENT_RESTAURANT warning unless the user
      confirms (`confirm_multi_restaurant=True` to append alongside existing items, or
      `replace_cart=True` to switch restaurants).
    - Stricter constraints (allergens, diet, max_total) are saved on the cart.
    - Every cart change bumps cart.version (invalidating existing confirmations).
    """
    if mode not in {"add", "set"}:
        return CartResult(
            ok=False,
            error_code="INVALID_MODE",
            message=f"Invalid mode '{mode}'. Use 'add' or 'set'.",
            next_step="Retry with mode='add' or mode='set'.",
        )
    if quantity < 0 or quantity > 50:
        return CartResult(
            ok=False,
            error_code="INVALID_QUANTITY",
            message="Quantity must be between 0 and 50.",
            next_step="Specify a valid quantity between 0 and 50.",
        )

    profile, cart, item_pairs, current_rest = await load_cart_bundle(session, user_id, for_update=True)

    # Persist any stricter constraints immediately so they cannot be forgotten
    if exclude_allergens:
        cart.extra_allergens = merge_allergens(cart.extra_allergens, normalize_allergens(exclude_allergens))
    if diet:
        strict_diet = merge_diets(cart.diet_override or profile.diet, diet)
        if strict_diet != profile.diet:
            cart.diet_override = strict_diet
    if max_total_rupees is not None:
        cart.max_total = merge_max_total(cart.max_total, int(round(max_total_rupees * 100)))

    dish = await session.scalar(select(Dish).where(Dish.id == dish_id.strip()))
    if not dish:
        return CartResult(
            ok=False,
            error_code="DISH_NOT_FOUND",
            message=f"Dish '{dish_id}' does not exist.",
            next_step="Call search_restaurants or get_menu to find valid dish IDs.",
            active_constraints=effective_constraints_for(profile, cart).to_dict(),
        )

    rest = await session.scalar(select(Restaurant).where(Restaurant.id == dish.restaurant_id))
    if not rest:
        return CartResult(
            ok=False,
            error_code="RESTAURANT_NOT_FOUND",
            message=f"Restaurant for dish '{dish_id}' not found.",
            next_step="Search for another restaurant.",
        )

    # Handle removal via mode="set" and quantity=0
    existing_item = next((ci for ci, _ in item_pairs if ci.dish_id == dish.id), None)
    if mode == "set" and quantity == 0:
        if existing_item is not None:
            await session.delete(existing_item)
            remaining = [(ci, d) for ci, d in item_pairs if ci.dish_id != dish.id]
            if not remaining:
                cart.restaurant_id = None
                primary_rest = None
            else:
                cart.restaurant_id = remaining[0][1].restaurant_id
                primary_rest = await session.scalar(select(Restaurant).where(Restaurant.id == cart.restaurant_id))
            cart.version += 1
            await session.commit()
            r_map = await load_cart_restaurants(session, remaining, primary_rest)
            return build_cart_result(profile, cart, remaining, primary_rest, restaurants_map=r_map)
        r_map = await load_cart_restaurants(session, item_pairs, current_rest)
        return build_cart_result(profile, cart, item_pairs, current_rest, warnings=["Item was not in cart."], restaurants_map=r_map)

    if mode == "add" and quantity == 0:
        r_map = await load_cart_restaurants(session, item_pairs, current_rest)
        return build_cart_result(profile, cart, item_pairs, current_rest, restaurants_map=r_map)

    # 1. Closed restaurant check
    if not is_restaurant_open(rest.is_open, rest.open_hours, utc_now()):
        await session.commit()  # persist stricter constraints if provided
        return CartResult(
            ok=False,
            error_code="RESTAURANT_CLOSED",
            message=f"{sanitize_name(rest.name)} is currently closed (open hours: {rest.open_hours} IST) and cannot take orders.",
            next_step="Search for an open restaurant instead.",
            active_constraints=effective_constraints_for(profile, cart).to_dict(),
        )

    # 2. Single-dish guardrail check (diet + allergens + fail-closed)
    constraints = effective_constraints_for(profile, cart)
    chk = check_dish(dish, constraints)
    if not chk.allowed:
        await session.commit()  # persist any stricter constraints
        return CartResult(
            ok=False,
            error_code=chk.error_code,
            message=chk.reason,
            next_step=chk.next_step,
            active_constraints=constraints.to_dict(),
        )

    # 3. Multi-restaurant warning & confirmation gate
    existing_rest_ids = {d.restaurant_id for _, d in item_pairs}
    has_other_items = bool(item_pairs) and (rest.id not in existing_rest_ids)
    if has_other_items and not replace_cart and not confirm_multi_restaurant:
        r_map = await load_cart_restaurants(session, item_pairs, current_rest)
        existing_names = sorted({sanitize_name(r.name, max_len=80) for r in r_map.values()})
        return CartResult(
            ok=False,
            error_code="DIFFERENT_RESTAURANT",
            message=(
                f"Your cart already has items from {', '.join(existing_names)}. "
                f"Adding '{sanitize_name(dish.name, max_len=80)}' from {sanitize_name(rest.name, max_len=80)} "
                f"will combine items from multiple restaurants in your cart."
            ),
            next_step=(
                "Warn the user that their cart already has items from another restaurant and ask if they wish to continue. "
                "If yes, call add_to_cart again with confirm_multi_restaurant=True to append it alongside existing items "
                "(or replace_cart=True only if they explicitly want to discard the existing items)."
            ),
            active_constraints=constraints.to_dict(),
        )

    # Compute prospective new quantity and total BEFORE mutating or wiping existing cart
    replacing = has_other_items and replace_cart
    if replacing:
        new_qty = quantity if mode == "set" else quantity
        prospective_total = dish.price * new_qty
    else:
        new_qty = quantity if mode == "set" else ((existing_item.qty if existing_item else 0) + quantity)
        prospective_total = dish.price * new_qty + sum(d.price * ci.qty for ci, d in item_pairs if ci.dish_id != dish.id)

    if constraints.max_total_paise is not None and prospective_total > constraints.max_total_paise:
        await session.commit()  # persist stricter constraints, keep existing cart intact!
        return CartResult(
            ok=False,
            error_code="BUDGET_EXCEEDED",
            message=(
                f"Adding this would bring the cart total to ₹{prospective_total / 100:.2f}, "
                f"exceeding the active limit of ₹{constraints.max_total_paise / 100:.2f}."
            ),
            next_step="Choose a cheaper dish or lower the quantity.",
            active_constraints=constraints.to_dict(),
        )

    # All validations passed — now atomically replace cart items if switching restaurants
    if replacing:
        await session.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
        item_pairs = []
        existing_item = None
        cart.restaurant_id = rest.id
    elif cart.restaurant_id is None:
        cart.restaurant_id = rest.id

    # Apply mutation and bump cart version
    if existing_item is None:
        ci = CartItem(cart_id=cart.id, dish_id=dish.id, qty=new_qty)
        session.add(ci)
        await session.flush()
        item_pairs.append((ci, dish))
    else:
        existing_item.qty = new_qty
    cart.version += 1
    await session.commit()

    primary_rest = rest if (replacing or current_rest is None) else current_rest
    r_map = await load_cart_restaurants(session, item_pairs, primary_rest)
    r_map[rest.id] = rest
    return build_cart_result(profile, cart, item_pairs, primary_rest, restaurants_map=r_map)

