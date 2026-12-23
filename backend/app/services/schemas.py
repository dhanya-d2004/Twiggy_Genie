from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

DietType = Literal["veg", "jain", "eggetarian", "nonveg"]
OrderStatus = Literal["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"]


# ---------- Auth & Profile ----------

class SignupRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=6, max_length=128)
    diet: DietType = "veg"
    allergens: list[str] = Field(default_factory=list)
    budget: int = Field(default=500, ge=0, description="Default budget in rupees")
    city: str = Field(default="Bengaluru", max_length=64)
    address: str | None = Field(default=None, max_length=500)
    lat: float | None = None
    lng: float | None = None


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=128)


class EvalTokenRequest(BaseModel):
    diet: DietType = "veg"
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(default="Bengaluru", max_length=64)
    budget: int = Field(default=500, ge=0, description="Budget in rupees")
    address: str | None = Field(default=None, max_length=500)


class EvalTokenResponse(BaseModel):
    token: str


class ProfileUpdateRequest(BaseModel):
    diet: DietType | None = None
    allergens: list[str] | None = None
    budget: int | None = Field(default=None, ge=0, description="Budget in rupees")
    city: str | None = Field(default=None, max_length=64)
    address: str | None = Field(default=None, max_length=500)
    lat: float | None = None
    lng: float | None = None


class ProfileResponse(BaseModel):
    user_id: int
    email: str
    diet: DietType
    allergens: list[str]
    budget_rupees: float
    budget_paise: int
    city: str
    address: str
    lat: float
    lng: float
    is_eval: bool = False


class TokenCreateRequest(BaseModel):
    label: str | None = Field(default="External MCP client", max_length=120)
    ttl_days: int = Field(default=30, ge=1, le=365)


class TokenInfo(BaseModel):
    id: int
    label: str | None
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None


class TokenCreateResponse(BaseModel):
    id: int
    label: str | None
    token: str
    expires_at: datetime


# ---------- Dishes, Restaurants, Search ----------

class DishSummary(BaseModel):
    id: str
    restaurant_id: str
    name: str
    price_rupees: float
    price_paise: int
    veg: bool
    contains_egg: bool
    jain: bool
    spice: int
    allergens: list[str]
    allergens_known: bool
    prep_min: int
    rating: float
    eta_min: int | None = None


class RestaurantSummary(BaseModel):
    id: str
    name: str
    city: str
    cuisines: list[str]
    rating: float
    open_hours: str
    is_open: bool
    price_band: int
    distance_km: float
    eta_min: int
    matching_dishes: list[DishSummary] = Field(default_factory=list)


class SearchResult(BaseModel):
    ok: bool = True
    restaurants: list[RestaurantSummary] = Field(default_factory=list)
    total_found: int = 0
    active_constraints: dict[str, Any] = Field(default_factory=dict)
    message: str | None = None


class MenuResult(BaseModel):
    ok: bool = True
    restaurant_id: str | None = None
    restaurant_name: str | None = None
    city: str | None = None
    cuisines: list[str] = Field(default_factory=list)
    open_hours: str | None = None
    is_open: bool = False
    eta_base_travel_min: int = 0
    dishes: list[DishSummary] = Field(default_factory=list)
    hidden_count: int = 0
    active_constraints: dict[str, Any] = Field(default_factory=dict)
    error_code: str | None = None
    message: str | None = None
    next_step: str | None = None


# ---------- Cart ----------

class CartItemInput(BaseModel):
    dish_id: str
    quantity: int = Field(ge=0, le=50)
    mode: Literal["add", "set"] = "add"
    exclude_allergens: list[str] = Field(default_factory=list)
    diet: DietType | None = None
    max_total_rupees: float | None = Field(default=None, ge=0)
    replace_cart: bool = False
    confirm_multi_restaurant: bool = False


class CartItemOut(BaseModel):
    dish_id: str
    restaurant_id: str | None = None
    restaurant_name: str | None = None
    name: str
    qty: int
    unit_price_rupees: float
    unit_price_paise: int
    line_total_rupees: float
    line_total_paise: int
    veg: bool
    contains_egg: bool
    jain: bool
    spice: int
    allergens: list[str]
    prep_min: int


class CartResult(BaseModel):
    ok: bool = True
    restaurant_id: str | None = None
    restaurant_name: str | None = None
    restaurant_is_open: bool = True
    items: list[CartItemOut] = Field(default_factory=list)
    total_rupees: float = 0.0
    total_paise: int = 0
    eta_min: int | None = None
    version: int = 1
    active_constraints: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    error_code: str | None = None
    message: str | None = None
    next_step: str | None = None


# ---------- Preview & Orders ----------

class PreviewResult(BaseModel):
    ok: bool = True
    confirmation_id: str | None = None
    restaurant_id: str | None = None
    restaurant_name: str | None = None
    items: list[CartItemOut] = Field(default_factory=list)
    total_rupees: float = 0.0
    total_paise: int = 0
    address: str | None = None
    eta_min: int | None = None
    expires_at: str | None = None
    high_value: bool = False
    warnings: list[str] = Field(default_factory=list)
    error_code: str | None = None
    message: str | None = None
    next_step: str | None = None


class PlaceOrderRequest(BaseModel):
    confirmation_id: str


class PlaceOrderResult(BaseModel):
    ok: bool = True
    order_id: str | None = None
    status: str | None = None
    total_rupees: float | None = None
    total_paise: int | None = None
    eta_at: str | None = None
    confirmation_id: str | None = None
    error_code: str | None = None
    message: str | None = None
    next_step: str | None = None


class OrderEventOut(BaseModel):
    id: int | None = None
    status: str
    at: str


class OrderItemOut(BaseModel):
    dish_id: str | None
    name: str
    unit_price_rupees: float
    unit_price_paise: int
    qty: int


class OrderOut(BaseModel):
    ok: bool = True
    order_id: str | None = None
    restaurant_id: str | None = None
    restaurant_name: str | None = None
    status: str | None = None
    total_rupees: float = 0.0
    total_paise: int = 0
    address: str | None = None
    eta_at: str | None = None
    created_at: str | None = None
    items: list[OrderItemOut] = Field(default_factory=list)
    history: list[OrderEventOut] = Field(default_factory=list)
    error_code: str | None = None
    message: str | None = None
    next_step: str | None = None


class OrderListItem(BaseModel):
    order_id: str
    restaurant_name: str | None
    status: str
    total_rupees: float
    total_paise: int
    eta_at: str
    created_at: str
    item_count: int


# ---------- Chat ----------

class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    thread_id: str | None = None

