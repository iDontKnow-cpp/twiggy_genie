from datetime import datetime, timezone
from uuid import uuid4
from fastapi import APIRouter, status

from app.schemas import OrderCreate, OrderOut, OrderStatus

router = APIRouter(prefix="/api/orders", tags=["orders"])

@router.post("", response_model=OrderOut, status_code=status.HTTP_201_CREATED)
def create_order(payload: OrderCreate):
    """Create a new order."""
    return {
        "order_id": f"ORD-{uuid4().hex[:8].upper()}",
        "created_at": datetime.now(timezone.utc),
        "status": OrderStatus.place,
        "restaurant_id": payload.restaurant_id,
        "customer_name": payload.customer_name,
        "customer_address": payload.customer_address,
        "items": [],       # populated after looking up dish IDs & prices
        "total_amount": 0.0, # computed by the server, never from payload
        "estimated_delivery_time": "30-40 mins",
    }