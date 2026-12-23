from datetime import datetime
from enum import Enum
from pydantic import BaseModel, Field
from typing import Optional

class OrderStatus(str, Enum):
    place = "Placed"
    accept = "Accepted"
    prepare = "Preparing"
    out = "Out for Delivery"
    deliver = "Delivered"

class OrderCreate(BaseModel):
    customer_name: str = Field(..., description="Name of the customer")
    customer_address: str = Field(..., description="Address of the customer")
    items: list[str] = Field(..., description="List of dishes in the order")
    restaurant_id: str = Field(..., description="Unique identifier for the restaurant")
    
class OrderUpdate(BaseModel):
    status: OrderStatus = Field(..., description="Updated status of the order")
    estimated_delivery_time: Optional[str] = Field(None, description="Estimated delivery time for the order")
    
class OrderOut(BaseModel):
    order_id: str 
    created_at: datetime
    status: OrderStatus 
    items: list[str] 
    restaurant_id: str 
    total_amount: float 
    estimated_delivery_time: str | None = None
    