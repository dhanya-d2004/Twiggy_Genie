"""Initial Twiggy & Genie schema (including chat_threads and GIN/pg_trgm indexes).

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-22
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
from sqlalchemy import text

from backend.app.services import models  # noqa: F401
from backend.app.services.db import Base

revision: str = "0001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    if is_pg:
        try:
            bind.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
        except Exception:
            pass
    # Idempotent baseline creation (safe on existing Neon databases too)
    Base.metadata.create_all(bind=bind)
    if is_pg:
        bind.execute(text("CREATE INDEX IF NOT EXISTS ix_dishes_allergens_gin ON dishes USING GIN (allergens)"))
        bind.execute(text("CREATE INDEX IF NOT EXISTS ix_restaurants_cuisines_gin ON restaurants USING GIN (cuisines)"))
        try:
            bind.execute(text("CREATE INDEX IF NOT EXISTS ix_dishes_name_trgm ON dishes USING GIN (name gin_trgm_ops)"))
            bind.execute(text("CREATE INDEX IF NOT EXISTS ix_restaurants_name_trgm ON restaurants USING GIN (name gin_trgm_ops)"))
        except Exception:
            pass


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)
