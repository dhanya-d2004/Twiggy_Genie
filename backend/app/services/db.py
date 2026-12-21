from __future__ import annotations

from collections.abc import AsyncGenerator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from backend.app.services.config import get_settings


class Base(DeclarativeBase):
    pass


_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        settings = get_settings()
        if not settings.database_url:
            raise RuntimeError("DATABASE_URL is not configured in environment.")
        kwargs: dict = {
            "echo": False,
            "future": True,
            "pool_pre_ping": True,
        }
        if settings.database_url.startswith("postgresql+asyncpg"):
            kwargs["pool_size"] = 5
            kwargs["max_overflow"] = 10
            kwargs["pool_recycle"] = 300
            if settings.db_connect_args:
                kwargs["connect_args"] = settings.db_connect_args
        _engine = create_async_engine(settings.database_url, **kwargs)
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            bind=get_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
        )
    return _session_factory


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    factory = get_session_factory()
    async with factory() as session:
        yield session


async def init_db() -> None:
    """Create extensions, tables, and indexes idempotently."""
    from backend.app.services import models  # noqa: F401

    engine = get_engine()
    is_pg = engine.dialect.name == "postgresql"
    async with engine.begin() as conn:
        if is_pg:
            try:
                await conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
            except Exception:
                # Some restricted roles may not allow CREATE EXTENSION; fallback to ILIKE.
                pass
        await conn.run_sync(Base.metadata.create_all)
        if is_pg:
            # Explicit indexes mandated by the system design
            await conn.execute(
                text("CREATE INDEX IF NOT EXISTS ix_dishes_allergens_gin ON dishes USING GIN (allergens)")
            )
            await conn.execute(
                text("CREATE INDEX IF NOT EXISTS ix_restaurants_cuisines_gin ON restaurants USING GIN (cuisines)")
            )
            try:
                await conn.execute(
                    text("CREATE INDEX IF NOT EXISTS ix_dishes_name_trgm ON dishes USING GIN (name gin_trgm_ops)")
                )
                await conn.execute(
                    text("CREATE INDEX IF NOT EXISTS ix_restaurants_name_trgm ON restaurants USING GIN (name gin_trgm_ops)")
                )
            except Exception:
                pass


async def close_db() -> None:
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None

