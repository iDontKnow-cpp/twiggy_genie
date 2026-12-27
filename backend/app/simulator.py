import asyncio
import os
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import Order
from app.schemas import OrderStatus

ORDER_TRANSITIONS = {
    OrderStatus.place.value: OrderStatus.accept.value,
    OrderStatus.accept.value: OrderStatus.prepare.value,
    OrderStatus.prepare.value: OrderStatus.out.value,
    OrderStatus.out.value: OrderStatus.deliver.value,
}
SIMULATOR_POLL_SECONDS = 5
SIMULATOR_STAGE_SECONDS = int(os.getenv("ORDER_SIMULATOR_STAGE_SECONDS", "15"))


def advance_order_lifecycle(
    db: Session,
    now: datetime | None = None,
    stage_seconds: int = SIMULATOR_STAGE_SECONDS,
) -> int:
    current_time = now or datetime.now(timezone.utc)
    transition_window = timedelta(seconds=stage_seconds)
    advanced = 0
    orders = (
        db.query(Order)
        .filter(Order.status.in_(ORDER_TRANSITIONS))
        .all()
    )
    for order in orders:
        updated_at = order.status_updated_at or order.created_at
        if updated_at.tzinfo is None:
            updated_at = updated_at.replace(tzinfo=timezone.utc)
        if current_time - updated_at < transition_window:
            continue
        order.status = ORDER_TRANSITIONS[order.status]
        order.status_updated_at = current_time
        advanced += 1
    if advanced:
        db.commit()
    return advanced


async def run_order_simulator() -> None:
    while True:
        with SessionLocal() as db:
            advance_order_lifecycle(db)
        await asyncio.sleep(SIMULATOR_POLL_SECONDS)
