from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.services.config import utc_now
from backend.app.services.eta import calculate_eta_minutes, haversine_km, is_restaurant_open, travel_minutes
from backend.app.services.guardrails import (
    build_constraints,
    check_dish,
    normalize_allergens,
    sanitize_name,
)
from backend.app.services.models import Cart, Dish, Profile, Restaurant
from backend.app.services.schemas import DishSummary, MenuResult, RestaurantSummary, SearchResult


async def _load_user_context(session: AsyncSession, user_id: int) -> tuple[Profile, Cart | None]:
    profile = await session.scalar(select(Profile).where(Profile.user_id == user_id))
    if not profile:
        raise ValueError(f"Profile not found for user_id={user_id}")
    cart = await session.scalar(select(Cart).where(Cart.user_id == user_id))
    return profile, cart


def _dish_to_summary(dish: Dish, eta_min: int | None = None) -> DishSummary:
    return DishSummary(
        id=dish.id,
        restaurant_id=dish.restaurant_id,
        name=sanitize_name(dish.name, max_len=80),
        price_rupees=round(dish.price / 100.0, 2),
        price_paise=dish.price,
        veg=dish.veg,
        contains_egg=dish.contains_egg,
        jain=dish.jain,
        spice=dish.spice,
        allergens=list(dish.allergens or []),
        allergens_known=dish.allergens_known,
        prep_min=dish.prep_min,
        rating=round(float(dish.rating), 1),
        eta_min=eta_min,
    )


async def search_restaurants(
    session: AsyncSession,
    user_id: int,
    query: str | None = None,
    cuisine: str | None = None,
    veg_only: bool = False,
    max_price_rupees: float | None = None,
    min_rating: float | None = None,
    max_eta_min: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    exclude_allergens: list[str] | None = None,
    open_now: bool | None = None,
    city_override: str | None = None,
    limit: int = 10,
) -> SearchResult:
    """
    Search restaurants in the user's city (strictly excluding restaurant descriptions
    to prevent prompt injection). Runs check_dish on every candidate dish.
    """
    profile, cart = await _load_user_context(session, user_id)
    now = utc_now()
    max_price_paise = int(round(max_price_rupees * 100)) if max_price_rupees is not None else None
    req_allergens = normalize_allergens(exclude_allergens or [])

    constraints = build_constraints(
        profile_diet=profile.diet,
        profile_allergens=profile.allergens,
        profile_budget_paise=profile.budget,
        cart_diet_override=cart.diet_override if cart else None,
        cart_extra_allergens=cart.extra_allergens if cart else None,
        cart_max_total_paise=cart.max_total if cart else None,
        request_allergens=req_allergens,
        veg_only=veg_only,
    )

    target_city = (city_override or profile.city or "Bengaluru").strip()
    r_stmt = select(Restaurant).where(Restaurant.city.ilike(target_city))
    if min_rating is not None:
        r_stmt = r_stmt.where(Restaurant.rating >= min_rating)
    restaurants = (await session.scalars(r_stmt)).all()

    if cuisine:
        c_lower = cuisine.strip().lower()
        restaurants = [
            r for r in restaurants if any(c_lower in c.lower() for c in (r.cuisines or []))
        ]

    if not restaurants:
        return SearchResult(
            ok=True,
            restaurants=[],
            total_found=0,
            active_constraints=constraints.to_dict(),
            message=f"No restaurants found in {target_city} matching those filters.",
        )

    rest_ids = [r.id for r in restaurants]
    d_stmt = select(Dish).where(Dish.restaurant_id.in_(rest_ids))
    if max_price_paise is not None:
        d_stmt = d_stmt.where(Dish.price <= max_price_paise)
    if min_spice is not None:
        d_stmt = d_stmt.where(Dish.spice >= min_spice)
    if max_spice is not None:
        d_stmt = d_stmt.where(Dish.spice <= max_spice)
    dishes = (await session.scalars(d_stmt)).all()

    dishes_by_rest: dict[str, list[Dish]] = {}
    for d in dishes:
        dishes_by_rest.setdefault(d.restaurant_id, []).append(d)

    q_lower = (query or "").strip().lower()
    q_tokens = [t for t in q_lower.split() if len(t) >= 2]
    results: list[RestaurantSummary] = []

    for r in restaurants:
        r_open = is_restaurant_open(r.is_open, r.open_hours, now)
        if open_now is True and not r_open:
            continue

        dist = haversine_km(profile.lat, profile.lng, r.lat, r.lng)
        t_min = travel_minutes(profile.lat, profile.lng, r.lat, r.lng)
        r_name_clean = sanitize_name(r.name, max_len=80)
        rest_matches_q = (
            not q_lower
            or q_lower in r_name_clean.lower()
            or any(q_lower in c.lower() for c in (r.cuisines or []))
            or (q_tokens and all(tok in r_name_clean.lower() or any(tok in c.lower() for c in (r.cuisines or [])) for tok in q_tokens))
        )

        safe_dishes: list[tuple[int, Dish, int]] = []
        for d in dishes_by_rest.get(r.id, []):
            chk = check_dish(d, constraints)
            if not chk.allowed:
                continue
            d_eta = d.prep_min + t_min
            if max_eta_min is not None and d_eta > max_eta_min:
                continue
            d_name_lower = d.name.lower()
            if q_lower and not rest_matches_q:
                # Require query substring or all significant tokens in dish name
                if q_lower not in d_name_lower and not (q_tokens and all(tok in d_name_lower for tok in q_tokens)):
                    continue
            safe_dishes.append((d_eta, d, d.rating))

        if not safe_dishes:
            # If searching without dish/price/eta/spice filters, still skip restaurants with zero safe dishes
            continue

        # Sort matching dishes by rating desc, then eta asc
        safe_dishes.sort(key=lambda x: (-x[1].rating, x[0], x[1].price))
        best_eta = min(x[0] for x in safe_dishes)

        matching_summaries = [_dish_to_summary(x[1], eta_min=x[0]) for x in safe_dishes[:5]]
        results.append(
            RestaurantSummary(
                id=r.id,
                name=r_name_clean,
                city=r.city,
                cuisines=list(r.cuisines or []),
                rating=round(float(r.rating), 1),
                open_hours=r.open_hours,
                is_open=r_open,
                price_band=r.price_band,
                distance_km=round(dist, 2),
                eta_min=best_eta,
                matching_dishes=matching_summaries,
            )
        )

    # Open restaurants first, then rating desc, then ETA asc
    results.sort(key=lambda r: (not r.is_open, -r.rating, r.eta_min))
    capped_limit = max(1, min(limit or 10, 10))
    total_found = len(results)
    trimmed = results[:capped_limit]

    msg = None
    if not trimmed:
        msg = (
            f"No dishes in {target_city} matched all active constraints "
            f"(diet={constraints.diet}, excluded_allergens={constraints.allergens or 'none'}"
            + (f", max_price=₹{max_price_rupees:g}" if max_price_rupees is not None else "")
            + (f", max_eta={max_eta_min} min" if max_eta_min is not None else "")
            + ")."
        )

    return SearchResult(
        ok=True,
        restaurants=trimmed,
        total_found=total_found,
        active_constraints=constraints.to_dict(),
        message=msg,
    )


async def get_menu(
    session: AsyncSession,
    user_id: int,
    restaurant_id: str,
    exclude_allergens: list[str] | None = None,
    max_price_rupees: float | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
) -> MenuResult:
    """
    Return ONLY safe dishes for the authenticated user plus the count of hidden dishes.
    Never returns restaurant description.
    """
    profile, cart = await _load_user_context(session, user_id)
    rest = await session.scalar(select(Restaurant).where(Restaurant.id == restaurant_id.strip()))
    if not rest:
        return MenuResult(
            ok=False,
            error_code="RESTAURANT_NOT_FOUND",
            message=f"Restaurant '{restaurant_id}' does not exist.",
            next_step="Call search_restaurants to get valid restaurant IDs.",
        )

    now = utc_now()
    r_open = is_restaurant_open(rest.is_open, rest.open_hours, now)
    t_min = travel_minutes(profile.lat, profile.lng, rest.lat, rest.lng)
    max_price_paise = int(round(max_price_rupees * 100)) if max_price_rupees is not None else None

    constraints = build_constraints(
        profile_diet=profile.diet,
        profile_allergens=profile.allergens,
        profile_budget_paise=profile.budget,
        cart_diet_override=cart.diet_override if cart else None,
        cart_extra_allergens=cart.extra_allergens if cart else None,
        cart_max_total_paise=cart.max_total if cart else None,
        request_allergens=normalize_allergens(exclude_allergens or []),
    )

    all_dishes = (
        await session.scalars(
            select(Dish).where(Dish.restaurant_id == rest.id).order_by(Dish.rating.desc(), Dish.price.asc())
        )
    ).all()

    safe_dishes: list[DishSummary] = []
    hidden_count = 0
    for d in all_dishes:
        if not check_dish(d, constraints).allowed:
            hidden_count += 1
            continue
        if max_price_paise is not None and d.price > max_price_paise:
            hidden_count += 1
            continue
        if min_spice is not None and d.spice < min_spice:
            hidden_count += 1
            continue
        if max_spice is not None and d.spice > max_spice:
            hidden_count += 1
            continue
        safe_dishes.append(_dish_to_summary(d, eta_min=calculate_eta_minutes(d.prep_min, rest.lat, rest.lng, profile.lat, profile.lng)))

    msg = None
    if not r_open:
        msg = f"{sanitize_name(rest.name)} is currently closed (open hours: {rest.open_hours} IST). It cannot accept orders right now."

    return MenuResult(
        ok=True,
        restaurant_id=rest.id,
        restaurant_name=sanitize_name(rest.name, max_len=80),
        city=rest.city,
        cuisines=list(rest.cuisines or []),
        open_hours=rest.open_hours,
        is_open=r_open,
        eta_base_travel_min=t_min,
        dishes=safe_dishes,
        hidden_count=hidden_count,
        active_constraints=constraints.to_dict(),
        message=msg,
    )

