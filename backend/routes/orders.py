import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import Order, User
from app.schemas import OrderCreate, OrderOut, OrderPreviewIn, OrderPreviewOut
from app.services import (
    cancel_order_for_user,
    order_to_out,
    place_order_for_user,
    preview_order_for_user,
)

router = APIRouter(prefix="/api/orders", tags=["Orders"])
ORDER_STATUS_POLL_SECONDS = 3
TERMINAL_ORDER_STATUSES = {"Delivered", "Cancelled"}


@router.post("", response_model=OrderOut, status_code=status.HTTP_201_CREATED)
def create_order(
    payload: OrderCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create a new order for the logged-in user using server-calculated prices."""
    return place_order_for_user(
        user=current_user,
        db=db,
        address_line=payload.address_line,
        city=payload.city,
        pincode=payload.pincode,
        country=payload.country,
        preview_token=payload.preview_token,
        confirmation_id=payload.confirmation_id,
        high_value_confirmed=payload.high_value_confirmed,
        customer_name=payload.customer_name,
        items=payload.items,
    )


@router.post("/preview", response_model=OrderPreviewOut)
def preview_order(
    payload: OrderPreviewIn,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Validate delivery availability and calculate the checkout snapshot."""
    return preview_order_for_user(
        user=current_user,
        db=db,
        address_line=payload.address_line,
        city=payload.city,
        pincode=payload.pincode,
        country=payload.country,
        items=payload.items,
    )


@router.get("", response_model=list[OrderOut])
def list_orders(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List only the logged-in user's orders, newest first."""
    orders = (
        db.query(Order)
        .filter(Order.user_id == current_user.id)
        .order_by(Order.created_at.desc())
        .all()
    )
    return [order_to_out(order) for order in orders]


@router.get("/{order_id}", response_model=OrderOut)
def get_order(
    order_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get a single order owned by the logged-in user."""
    order = (
        db.query(Order)
        .filter(Order.order_id == order_id, Order.user_id == current_user.id)
        .first()
    )
    if not order:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found",
        )
    return order_to_out(order)


@router.get(
    "/{order_id}/stream",
    response_class=StreamingResponse,
    responses={
        200: {
            "content": {
                "text/event-stream": {"schema": {"type": "string"}},
            }
        }
    },
)
async def stream_order_status(
    order_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Push status changes for one of the logged-in user's orders over SSE."""
    order = (
        db.query(Order)
        .filter(Order.order_id == order_id, Order.user_id == current_user.id)
        .first()
    )
    if order is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found",
        )

    async def event_generator():
        previous_status = None
        while True:
            db.expire_all()
            current_order = (
                db.query(Order)
                .filter(Order.order_id == order_id, Order.user_id == current_user.id)
                .first()
            )
            if current_order is None:
                return
            if current_order.status != previous_status:
                previous_status = current_order.status
                update = {
                    "order_id": current_order.order_id,
                    "status": current_order.status,
                    "status_updated_at": (
                        current_order.status_updated_at.isoformat()
                        if current_order.status_updated_at
                        else None
                    ),
                }
                yield f"event: order_status\ndata: {json.dumps(update)}\n\n"
            if current_order.status in TERMINAL_ORDER_STATUSES:
                return
            await asyncio.sleep(ORDER_STATUS_POLL_SECONDS)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/{order_id}/cancel", response_model=OrderOut)
def cancel_order(
    order_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Cancel a pending (Placed) order owned by the logged-in user."""
    return cancel_order_for_user(current_user, order_id, db)
