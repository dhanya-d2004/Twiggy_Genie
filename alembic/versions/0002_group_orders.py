"""Add group_orders and group_order_items tables.

Revision ID: 0002_group_orders
Revises: 0001_initial_schema
Create Date: 2026-12-23
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
from backend.app.services import models  # noqa: F401
from backend.app.services.db import Base

revision: str = "0002_group_orders"
down_revision: Union[str, None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    op.drop_table("group_order_items")
    op.drop_table("group_orders")
