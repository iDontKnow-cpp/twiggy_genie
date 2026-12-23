from datetime import datetime
from enum import Enum
from pydantic import BaseModel, Field, ConfigDict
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
class OrderCreate(BaseModel):
    restaurant_id: str = Field(..., min_length=1, description="Restaurant ID, e.g. R001")
    customer_name: str = Field(..., min_length=2, max_length=100)
    customer_address: str = Field(..., min_length=5, max_length=500)
    items: list[OrderItemIn] = Field(..., min_length=1, description="dishes and the quantity in the order")
    
class OrderUpdate(BaseModel):
    status: OrderStatus | None = Field(default=None, description="Updated status of the order")
    estimated_delivery_time: str | None = Field(
        default=None, description="Estimated delivery time"
    )
class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    
    order_id: str 
    created_at: datetime
    status: OrderStatus 
    items: dict[str, OrderItemIn] 
    restaurant_id: str 
    total_amount: float 
    estimated_delivery_time: str | None = None
    