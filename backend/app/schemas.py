from datetime import datetime
from enum import Enum
from pydantic import BaseModel, ConfigDict, Field


# ---------- Auth ----------

class RegisterIn(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=6, max_length=128)
    address: str = Field(default="", max_length=500)


class LoginIn(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=1, max_length=128)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: str
    address: str
    has_mcp_token: bool
    mcp_token_created_at: datetime | None = None
    created_at: datetime


class AuthOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class McpTokenOut(BaseModel):
    token: str
    created_at: datetime
    note: str = "Copy this token now. Only its SHA-256 hash is stored, so it will not be shown again."


# ---------- Restaurants & Dishes ----------

class RestaurantOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    restaurant_id: str
    name: str
    cuisine: str
    rating: float | None = None
    prep_minutes: int | None = None
    distance_km: float | None = None
    is_open: bool


class DishOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    dish_id: str
    restaurant_id: str
    name: str
    price: float
    veg_type: str
    jain_friendly: bool
    allergens: list[str]
    is_available: bool


# ---------- Cart ----------

class CartItemAdd(BaseModel):
    # No price field here: the server always reads the price from the database.
    dish_id: str = Field(..., min_length=1, description="Dish ID, e.g. D0001")
    quantity: int = Field(default=1, ge=1, le=20)


class CartItemUpdate(BaseModel):
    quantity: int = Field(..., ge=1, le=20)


class CartItemOut(BaseModel):
    id: int
    dish_id: str
    dish_name: str
    restaurant_id: str
    unit_price: float
    quantity: int
    line_total: float


class CartOut(BaseModel):
    items: list[CartItemOut]
    restaurant_id: str | None = None
    total_items: int
    subtotal: float
    delivery_fee: float
    total_amount: float


# ---------- Orders ----------

class OrderStatus(str, Enum):
    place = "Placed"
    accept = "Accepted"
    prepare = "Preparing"
    out = "Out for Delivery"
    deliver = "Delivered"
    cancel = "Cancelled"


class OrderItemIn(BaseModel):
    dish_id: str = Field(..., min_length=1, description="Dish ID, e.g. D0001")
    quantity: int = Field(..., ge=1, le=20, description="Quantity of this dish")


class OrderItemOut(BaseModel):
    dish_id: str
    dish_name: str
    quantity: int
    unit_price: float
    line_total: float


class OrderCreate(BaseModel):
    # All fields are optional when ordering from the logged-in user's cart.
    customer_name: str | None = Field(default=None, max_length=100)
    customer_address: str | None = Field(default=None, max_length=500)
    items: list[OrderItemIn] | None = Field(
        default=None,
        description="Optional list of dishes. If omitted, the user's cart is used.",
    )


class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    order_id: str
    user_id: int
    restaurant_id: str
    customer_name: str
    customer_address: str
    created_at: datetime
    status: OrderStatus
    items: list[OrderItemOut]
    total_amount: float
    estimated_delivery_time: str | None = None
    