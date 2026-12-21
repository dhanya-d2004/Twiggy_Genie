from __future__ import annotations

import asyncio
import csv
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from backend.app.services.config import normalize_city
from backend.app.services.db import close_db, get_engine, get_session_factory, init_db
from backend.app.services.guardrails import normalize_allergens
from backend.app.services.models import Dish, Restaurant

DATA_DIR = ROOT_DIR / "data"
RESTAURANTS_CSV = DATA_DIR / "restaurants.csv"
DISHES_CSV = DATA_DIR / "dishes.csv"


def _parse_bool(raw: str) -> bool:
    return str(raw).strip().lower() in {"true", "1", "yes", "t"}


def _parse_cuisines(raw: str) -> list[str]:
    parts = [p.strip() for p in raw.replace(";", ",").split(",") if p.strip()]
    return parts or ["Indian"]


def load_restaurants_from_csv(csv_path: Path = RESTAURANTS_CSV) -> list[dict]:
    rows: list[dict] = []
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append(
                {
                    "id": row["id"].strip(),
                    "name": row["name"].strip(),
                    "city": normalize_city(row["city"]),
                    "cuisines": _parse_cuisines(row.get("cuisine", "")),
                    "rating": float(row.get("rating", 4.0)),
                    "lat": float(row["lat"]),
                    "lng": float(row["lng"]),
                    "open_hours": row.get("open_hours", "10:00-23:00").strip(),
                    "is_open": _parse_bool(row.get("is_open", "True")),
                    "price_band": int(float(row.get("price_band", 2))),
                    "description": row.get("description", "").strip(),
                }
            )
    return rows


def load_dishes_from_csv(csv_path: Path = DISHES_CSV) -> list[dict]:
    rows: list[dict] = []
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            veg_type = row.get("veg_type", "").strip().lower()
            raw_allergens = row.get("allergens", "")
            allergens = normalize_allergens([raw_allergens]) if raw_allergens else []
            is_veg = veg_type == "veg"
            # Note: In dishes.csv, nonveg items like Chicken Kathi Roll can also list 'egg' allergen.
            # We mark contains_egg=True whenever veg_type=='egg' OR 'egg' is in allergens.
            contains_egg = (veg_type == "egg") or ("egg" in allergens)
            jain_flag = _parse_bool(row.get("jain_friendly", "False")) and is_veg and not contains_egg
            # Store price as integer paise (CSV values are rupees)
            price_paise = int(round(float(row["price"]) * 100))
            spice = max(0, min(5, int(float(row.get("spice_level", 2)))))
            prep_min = max(0, int(float(row.get("prep_minutes", 15))))
            rows.append(
                {
                    "id": row["id"].strip(),
                    "restaurant_id": row["restaurant_id"].strip(),
                    "name": row["name"].strip(),
                    "price": price_paise,
                    "veg": is_veg,
                    "contains_egg": contains_egg,
                    "veg_type": veg_type if veg_type in {"veg", "egg", "nonveg"} else "unknown",
                    "jain": jain_flag,
                    "spice": spice,
                    "allergens": allergens,
                    "allergens_known": True,
                    "prep_min": prep_min,
                    "rating": float(row.get("rating", 4.0)),
                }
            )
    return rows


async def seed_database() -> None:
    print("Initializing database schema and indexes...")
    await init_db()

    restaurants = load_restaurants_from_csv()
    dishes = load_dishes_from_csv()
    print(f"Loaded {len(restaurants)} restaurants and {len(dishes)} dishes from CSV.")

    engine = get_engine()
    if engine.dialect.name != "postgresql":
        raise RuntimeError(f"Expected PostgreSQL database, got {engine.dialect.name}")

    factory = get_session_factory()
    async with factory() as session:
        async with session.begin():
            # Upsert restaurants idempotently
            rest_stmt = pg_insert(Restaurant).values(restaurants)
            rest_update = {
                col.name: getattr(rest_stmt.excluded, col.name)
                for col in Restaurant.__table__.columns
                if col.name != "id"
            }
            await session.execute(rest_stmt.on_conflict_do_update(index_elements=["id"], set_=rest_update))

            # Upsert dishes in chunks idempotently
            chunk_size = 500
            for i in range(0, len(dishes), chunk_size):
                chunk = dishes[i : i + chunk_size]
                dish_stmt = pg_insert(Dish).values(chunk)
                dish_update = {
                    col.name: getattr(dish_stmt.excluded, col.name)
                    for col in Dish.__table__.columns
                    if col.name != "id"
                }
                await session.execute(dish_stmt.on_conflict_do_update(index_elements=["id"], set_=dish_update))

        r_count = await session.scalar(select(func.count()).select_from(Restaurant))
        d_count = await session.scalar(select(func.count()).select_from(Dish))
        print(f"Seed complete! Database now has {r_count} restaurants and {d_count} dishes.")

    await close_db()


if __name__ == "__main__":
    asyncio.run(seed_database())
