from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.services.db import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_eval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    profile: Mapped["Profile"] = relationship("Profile", back_populates="user", uselist=False, cascade="all, delete-orphan")
    tokens: Mapped[list["ApiToken"]] = relationship("ApiToken", back_populates="user", cascade="all, delete-orphan")
    cart: Mapped["Cart | None"] = relationship("Cart", back_populates="user", uselist=False, cascade="all, delete-orphan")


class Profile(Base):
    __tablename__ = "profiles"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    diet: Mapped[str] = mapped_column(String(32), nullable=False, default="veg")
    allergens: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    budget: Mapped[int] = mapped_column(Integer, nullable=False, default=50000)  # paise
    city: Mapped[str] = mapped_column(String(64), nullable=False, default="Bengaluru")
    address: Mapped[str] = mapped_column(Text, nullable=False, default="MG Road, Bengaluru")
    lat: Mapped[float] = mapped_column(Float, nullable=False, default=12.96801)
    lng: Mapped[float] = mapped_column(Float, nullable=False, default=77.58710)

    __table_args__ = (
        CheckConstraint("diet IN ('veg', 'jain', 'eggetarian', 'nonveg')", name="ck_profiles_diet"),
        CheckConstraint("budget >= 0", name="ck_profiles_budget_nonneg"),
    )

    user: Mapped["User"] = relationship("User", back_populates="profile")


class ApiToken(Base):
    __tablename__ = "api_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    label: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped["User"] = relationship("User", back_populates="tokens")


class Restaurant(Base):
    __tablename__ = "restaurants"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # R001..R120
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    city: Mapped[str] = mapped_column(String(64), nullable=False)
    cuisines: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    rating: Mapped[float] = mapped_column(Float, nullable=False, default=4.0)
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lng: Mapped[float] = mapped_column(Float, nullable=False)
    open_hours: Mapped[str] = mapped_column(String(32), nullable=False, default="10:00-23:00")
    is_open: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    price_band: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")

    __table_args__ = (
        Index("ix_restaurants_city", "city"),
    )

    dishes: Mapped[list["Dish"]] = relationship("Dish", back_populates="restaurant", cascade="all, delete-orphan")


class Dish(Base):
    __tablename__ = "dishes"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # D0001..D3000
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    price: Mapped[int] = mapped_column(Integer, nullable=False)  # integer paise
    veg: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    contains_egg: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    veg_type: Mapped[str] = mapped_column(String(16), nullable=False, default="veg")
    jain: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    spice: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    allergens: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    allergens_known: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    prep_min: Mapped[int] = mapped_column(Integer, nullable=False, default=15)
    rating: Mapped[float] = mapped_column(Float, nullable=False, default=4.0)

    __table_args__ = (
        Index("ix_dishes_restaurant_price", "restaurant_id", "price"),
        CheckConstraint("price >= 0", name="ck_dishes_price_nonneg"),
        CheckConstraint("spice >= 0 AND spice <= 5", name="ck_dishes_spice_range"),
        CheckConstraint("prep_min >= 0", name="ck_dishes_prep_nonneg"),
    )

    restaurant: Mapped["Restaurant"] = relationship("Restaurant", back_populates="dishes")


class Cart(Base):
    __tablename__ = "carts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    restaurant_id: Mapped[str | None] = mapped_column(ForeignKey("restaurants.id", ondelete="SET NULL"), nullable=True)
    extra_allergens: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    diet_override: Mapped[str | None] = mapped_column(String(32), nullable=True)
    max_total: Mapped[int | None] = mapped_column(Integer, nullable=True)  # integer paise
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    user: Mapped["User"] = relationship("User", back_populates="cart")
    restaurant: Mapped["Restaurant | None"] = relationship("Restaurant")
    items: Mapped[list["CartItem"]] = relationship("CartItem", back_populates="cart", cascade="all, delete-orphan")


class CartItem(Base):
    __tablename__ = "cart_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    cart_id: Mapped[int] = mapped_column(ForeignKey("carts.id", ondelete="CASCADE"), nullable=False, index=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id", ondelete="CASCADE"), nullable=False)
    qty: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        CheckConstraint("qty > 0", name="ck_cart_items_qty_positive"),
        UniqueConstraint("cart_id", "dish_id", name="uq_cart_items_cart_dish"),
    )

    cart: Mapped["Cart"] = relationship("Cart", back_populates="items")
    dish: Mapped["Dish"] = relationship("Dish")


class Confirmation(Base):
    __tablename__ = "confirmations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    cart_version: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    total: Mapped[int] = mapped_column(Integer, nullable=False)  # integer paise
    is_high_value_reconfirm: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    parent_confirmation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    restaurant_id: Mapped[str | None] = mapped_column(ForeignKey("restaurants.id", ondelete="SET NULL"), nullable=True)
    confirmation_id: Mapped[str] = mapped_column(ForeignKey("confirmations.id"), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PLACED", index=True)
    total: Mapped[int] = mapped_column(Integer, nullable=False)  # integer paise
    address: Mapped[str] = mapped_column(Text, nullable=False, default="")
    eta_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    next_transition_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    items: Mapped[list["OrderItem"]] = relationship("OrderItem", back_populates="order", cascade="all, delete-orphan")
    events: Mapped[list["OrderEvent"]] = relationship("OrderEvent", back_populates="order", cascade="all, delete-orphan", order_by="OrderEvent.at")


class OrderItem(Base):
    __tablename__ = "order_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True)
    dish_id: Mapped[str | None] = mapped_column(ForeignKey("dishes.id", ondelete="SET NULL"), nullable=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    unit_price: Mapped[int] = mapped_column(Integer, nullable=False)  # integer paise
    qty: Mapped[int] = mapped_column(Integer, nullable=False)

    order: Mapped["Order"] = relationship("Order", back_populates="items")


class OrderEvent(Base):
    __tablename__ = "order_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    order: Mapped["Order"] = relationship("Order", back_populates="events")


class ChatThread(Base):
    """
    Persistent conversation & confirmation-gate state for Genie.
    Ensures pending preview confirmations survive server restarts and work across workers.
    Cart items and hard constraints always remain in `carts` / `cart_items` as source of truth.
    """
    __tablename__ = "chat_threads"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    thread_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    messages: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    pending_confirmation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    awaiting_high_value: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_search_results: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    last_preview: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class GroupOrder(Base):
    """
    Shareable group order created by a logged-in host.
    Friends add items via `/group/{share_token}` without needing an account;
    the host merges all items into their own guarded cart before preview/place.
    """
    __tablename__ = "group_orders"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # GRP-XXXXXX
    host_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    share_token: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(120), nullable=False, default="Group Order")
    city: Mapped[str] = mapped_column(String(64), nullable=False, default="Bengaluru")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="OPEN", index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        CheckConstraint("status IN ('OPEN', 'MERGED', 'CANCELLED')", name="ck_group_orders_status"),
    )

    items: Mapped[list["GroupOrderItem"]] = relationship(
        "GroupOrderItem", back_populates="group_order", cascade="all, delete-orphan", order_by="GroupOrderItem.id"
    )


class GroupOrderItem(Base):
    __tablename__ = "group_order_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    group_order_id: Mapped[str] = mapped_column(ForeignKey("group_orders.id", ondelete="CASCADE"), nullable=False, index=True)
    guest_name: Mapped[str] = mapped_column(String(80), nullable=False)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id", ondelete="CASCADE"), nullable=False)
    qty: Mapped[int] = mapped_column(Integer, nullable=False)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        CheckConstraint("qty > 0", name="ck_group_order_items_qty_positive"),
    )

    group_order: Mapped["GroupOrder"] = relationship("GroupOrder", back_populates="items")
    dish: Mapped["Dish"] = relationship("Dish")
