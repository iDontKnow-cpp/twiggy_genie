from datetime import datetime
from enum import Enum
from pydantic import BaseModel, ConfigDict, Field, field_validator


# ---------- Auth ----------

class RegisterIn(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=6, max_length=128)


class LoginIn(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=1, max_length=128)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: str
    address: str | None = None
    city: str | None = None
    pincode: str | None = None
    diet_preference: str
    allergens: list[str]
    default_budget: float
    has_mcp_token: bool
    mcp_token_created_at: datetime | None = None
    created_at: datetime


class ProfileUpdateIn(BaseModel):
    address: str | None = Field(default=None, max_length=500)
    city: str | None = Field(default=None, max_length=100)
    pincode: str | None = Field(default=None, min_length=6, max_length=6)
    diet_preference: str | None = Field(default=None, pattern="^(any|veg|non_veg|jain)$")
    allergens: list[str] | None = Field(default=None, max_length=30)
    default_budget: float | None = Field(default=None, gt=0, le=100000)

    @field_validator("allergens")
    @classmethod
    def normalize_allergens(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        normalized = list(dict.fromkeys(value.strip().casefold() for value in values if value.strip()))
        if any(len(value) > 50 for value in normalized):
            raise ValueError("Allergen names must be 50 characters or fewer.")
        return normalized


class AuthOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    mcp_token: str
    user: UserOut


class McpTokenOut(BaseModel):
    token: str
    created_at: datetime
    note: str = "Provisioned automatically for this account; only its hash is stored."


# ---------- Restaurants & Dishes ----------

class RestaurantOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    restaurant_id: str
    name: str
    city: str
    cuisine: str
    description: str = ""
    rating: float | None = None
    is_open: bool
    delivery_eta_minutes: int | None = None


class DishOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    dish_id: str
    restaurant_id: str
    name: str
    price: float
    prep_minutes: int
    spice_level: int | None = None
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


class DeliveryAddressIn(BaseModel):
    address_line: str | None = Field(default=None, max_length=500)
    city: str | None = Field(default=None, max_length=100)
    pincode: str | None = Field(default=None, max_length=20)
    country: str | None = Field(default="India", max_length=50)
    items: list[OrderItemIn] | None = Field(
        default=None,
        description="Optional list of dishes. If omitted, the user's cart is used.",
    )


class OrderPreviewIn(DeliveryAddressIn):
    pass


class OrderPreviewOut(BaseModel):
    restaurant_id: str
    address: dict[str, str]
    items: list[OrderItemOut]
    subtotal: float
    delivery_fee: float
    total_amount: float
    distance_km: float
    estimated_delivery_time: str
    preview_token: str
    confirmation_id: str


class OrderCreate(DeliveryAddressIn):
    # A signed server preview is required so changed carts/addresses must be reviewed again.
    preview_token: str | None = Field(default=None, min_length=1)
    confirmation_id: str | None = Field(default=None, min_length=1)
    high_value_confirmed: bool = False
    customer_name: str | None = Field(default=None, max_length=100)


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
    