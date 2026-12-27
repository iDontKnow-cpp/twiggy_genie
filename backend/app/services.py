from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import uuid4

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models import CartItem, Dish, Order, OrderItem, Restaurant, User
from app.delivery import (
    build_delivery_quote,
    normalize_delivery_address,
    signed_snapshot,
    verify_snapshot,
)
from app.schemas import (
    CartItemOut,
    CartOut,
    OrderItemIn,
    OrderItemOut,
    OrderOut,
    OrderPreviewOut,
    OrderStatus,
)

DELIVERY_FEE = Decimal("40.00")
ALLERGEN_ALIASES = {
    "moongfali": "peanut",
    "groundnut": "peanut",
    "milk": "dairy",
}


def normalize_allergen(value: str) -> str:
    normalized = value.strip().casefold()
    return ALLERGEN_ALIASES.get(normalized, normalized)


def validate_dish_for_user(user: User, dish: Dish) -> None:
    """Enforce saved diet and allergen preferences at the server write boundary."""
    diet = (user.diet_preference or "any").casefold()
    if diet == "veg" and dish.veg_type != "veg":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This dish does not match your vegetarian profile.",
        )
    if diet == "jain" and (
        dish.veg_type != "veg" or not dish.jain_friendly
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This dish does not match your Jain profile.",
        )

    blocked_allergens = {
        normalize_allergen(allergen) for allergen in (user.allergens or [])
    }
    dish_allergens = {
        normalize_allergen(allergen) for allergen in (dish.allergens or [])
    }
    matched_allergens = blocked_allergens.intersection(dish_allergens)
    if matched_allergens:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "ALLERGEN_CONFLICT",
                "message": "This dish contains an allergen in your saved profile.",
            },
        )


def build_cart_out(user_id: int, db: Session) -> CartOut:
    """Read the user's cart from Postgres and calculate totals on the server."""
    rows = db.query(CartItem).filter(CartItem.user_id == user_id).all()
    items: list[CartItemOut] = []
    subtotal = Decimal("0.00")
    total_items = 0
    restaurant_id: str | None = None

    for row in rows:
        dish = row.dish
        if not dish:
            continue
        unit_price = Decimal(str(dish.price))
        line_total = unit_price * row.quantity
        subtotal += line_total
        total_items += row.quantity
        restaurant_id = dish.restaurant_id

        items.append(
            CartItemOut(
                id=row.id,
                dish_id=dish.dish_id,
                dish_name=dish.name,
                restaurant_id=dish.restaurant_id,
                unit_price=float(unit_price),
                quantity=row.quantity,
                line_total=float(line_total),
            )
        )

    delivery_fee = DELIVERY_FEE if items else Decimal("0.00")
    total_amount = subtotal + delivery_fee

    return CartOut(
        items=items,
        restaurant_id=restaurant_id,
        total_items=total_items,
        subtotal=float(subtotal),
        delivery_fee=float(delivery_fee),
        total_amount=float(total_amount),
    )


def add_dish_to_cart(user_id: int, dish_id: str, quantity: int, db: Session) -> CartOut:
    """Add a dish to the user's cart (or increase its quantity if already present)."""
    if quantity < 1 or quantity > 20:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Quantity must be between 1 and 20",
        )

    dish = db.query(Dish).filter(Dish.dish_id == dish_id).first()
    if not dish:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dish not found")
    if not dish.is_available:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This dish is currently unavailable",
        )
    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )
    validate_dish_for_user(user, dish)

    # Keep a cart tied to one restaurant at a time.
    existing_items = db.query(CartItem).filter(CartItem.user_id == user_id).all()
    if existing_items:
        current_restaurant = existing_items[0].dish.restaurant_id
        if current_restaurant != dish.restaurant_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Your cart already has items from another restaurant. Clear it first.",
            )

    existing = (
        db.query(CartItem)
        .filter(CartItem.user_id == user_id, CartItem.dish_id == dish_id)
        .first()
    )
    if existing:
        new_qty = existing.quantity + quantity
        if new_qty > 20:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Maximum quantity per dish is 20",
            )
        existing.quantity = new_qty
    else:
        db.add(CartItem(user_id=user_id, dish_id=dish_id, quantity=quantity))

    db.commit()
    return build_cart_out(user_id, db)


def update_cart_item_qty(user_id: int, dish_id: str, quantity: int, db: Session) -> CartOut:
    """Update the quantity of a dish in the user's cart."""
    if quantity < 1 or quantity > 20:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Quantity must be between 1 and 20",
        )

    row = (
        db.query(CartItem)
        .filter(CartItem.user_id == user_id, CartItem.dish_id == dish_id)
        .first()
    )
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Dish not found in your cart",
        )
    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    validate_dish_for_user(user, row.dish)

    row.quantity = quantity
    db.commit()
    return build_cart_out(user_id, db)


def replace_dish_in_cart(
    user_id: int,
    old_dish_id: str,
    new_dish_id: str,
    db: Session,
) -> CartOut:
    row = (
        db.query(CartItem)
        .filter(CartItem.user_id == user_id, CartItem.dish_id == old_dish_id)
        .first()
    )
    new_dish = db.query(Dish).filter(Dish.dish_id == new_dish_id).first()
    user = db.query(User).filter(User.id == user_id).first()
    if row is None or new_dish is None or user is None:
        raise HTTPException(status_code=404, detail="Cart item or replacement dish not found")
    if not new_dish.is_available:
        raise HTTPException(status_code=400, detail="This dish is currently unavailable")
    validate_dish_for_user(user, new_dish)
    if row.dish.restaurant_id != new_dish.restaurant_id:
        raise HTTPException(
            status_code=400,
            detail="A replacement dish must come from the same restaurant.",
        )

    duplicate = (
        db.query(CartItem)
        .filter(
            CartItem.user_id == user_id,
            CartItem.dish_id == new_dish_id,
            CartItem.id != row.id,
        )
        .first()
    )
    if duplicate:
        if duplicate.quantity + row.quantity > 20:
            raise HTTPException(status_code=400, detail="Maximum quantity per dish is 20")
        duplicate.quantity += row.quantity
        db.delete(row)
    else:
        row.dish_id = new_dish_id
    db.commit()
    return build_cart_out(user_id, db)


def remove_dish_from_cart(user_id: int, dish_id: str, db: Session) -> CartOut:
    """Remove a dish from the user's cart."""
    row = (
        db.query(CartItem)
        .filter(CartItem.user_id == user_id, CartItem.dish_id == dish_id)
        .first()
    )
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Dish not found in your cart",
        )

    db.delete(row)
    db.commit()
    return build_cart_out(user_id, db)


def clear_cart_for_user(user_id: int, db: Session) -> CartOut:
    """Delete all items from the user's cart."""
    db.query(CartItem).filter(CartItem.user_id == user_id).delete()
    db.commit()
    return build_cart_out(user_id, db)


def order_to_out(order: Order) -> OrderOut:
    """Convert an Order database model to OrderOut schema."""
    item_list: list[OrderItemOut] = []
    for item in order.items:
        unit_price = Decimal(str(item.unit_price))
        dish_name = item.dish.name if item.dish else item.dish_id
        item_list.append(
            OrderItemOut(
                dish_id=item.dish_id,
                dish_name=dish_name,
                quantity=item.quantity,
                unit_price=float(unit_price),
                line_total=float(unit_price * item.quantity),
            )
        )

    return OrderOut(
        order_id=order.order_id,
        user_id=order.user_id,
        restaurant_id=order.restaurant_id,
        customer_name=order.customer_name,
        customer_address=order.customer_address,
        created_at=order.created_at,
        status=OrderStatus(order.status),
        items=item_list,
        total_amount=float(order.total_amount),
        estimated_delivery_time=order.estimated_delivery_time,
    )


def _get_order_pairs(
    user: User,
    db: Session,
    items: list[OrderItemIn] | None,
) -> tuple[list[tuple[Dish, int]], bool]:
    using_cart = not items
    pairs: list[tuple[Dish, int]] = []

    if using_cart:
        cart_rows = db.query(CartItem).filter(CartItem.user_id == user.id).all()
        if not cart_rows:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Your cart is empty",
            )
        for row in cart_rows:
            if not row.dish or not row.dish.is_available:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Dish {row.dish_id} is unavailable",
                )
            validate_dish_for_user(user, row.dish)
            pairs.append((row.dish, row.quantity))
    else:
        for req_item in items or []:
            dish = db.query(Dish).filter(Dish.dish_id == req_item.dish_id).first()
            if not dish:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Dish {req_item.dish_id} not found",
                )
            if not dish.is_available:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Dish {req_item.dish_id} is unavailable",
                )
            validate_dish_for_user(user, dish)
            pairs.append((dish, req_item.quantity))

    restaurant_ids = {dish.restaurant_id for dish, _ in pairs}
    if len(restaurant_ids) != 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="All dishes in an order must be from the same restaurant",
        )
    return pairs, using_cart


def _build_order_snapshot(
    user: User,
    db: Session,
    address_line: str | None,
    city: str | None,
    pincode: str | None,
    country: str | None,
    items: list[OrderItemIn] | None = None,
) -> tuple[dict[str, Any], list[tuple[Dish, int]], bool, Restaurant, dict[str, Any]]:
    pairs, using_cart = _get_order_pairs(user, db, items)
    restaurant_id = pairs[0][0].restaurant_id
    restaurant = (
        db.query(Restaurant)
        .filter(Restaurant.restaurant_id == restaurant_id)
        .first()
    )
    if not restaurant:
        raise HTTPException(status_code=404, detail="Restaurant not found")

    serviceable_cities = tuple(
        row[0]
        for row in db.query(Restaurant.city).distinct().order_by(Restaurant.city).all()
        if row[0]
    )
    address = normalize_delivery_address(
        address_line,
        city,
        pincode,
        country,
        serviceable_cities=serviceable_cities
        or ("Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"),
    )
    quote = build_delivery_quote(restaurant, pairs, address)

    subtotal = Decimal("0.00")
    preview_items: list[OrderItemOut] = []
    item_snapshot = []
    for dish, quantity in pairs:
        price = Decimal(str(dish.price))
        subtotal += price * quantity
        preview_items.append(
            OrderItemOut(
                dish_id=dish.dish_id,
                dish_name=dish.name,
                quantity=quantity,
                unit_price=float(price),
                line_total=float(price * quantity),
            )
        )
        item_snapshot.append(
            {
                "dish_id": dish.dish_id,
                "quantity": quantity,
                "unit_price": str(price),
                "prep_minutes": dish.prep_minutes,
                "available": dish.is_available,
            }
        )

    total_amount = subtotal + DELIVERY_FEE
    snapshot = {
        "user_id": user.id,
        "restaurant": {
            "restaurant_id": restaurant.restaurant_id,
            "city": restaurant.city,
            "is_open": restaurant.is_open,
            "latitude": restaurant.latitude,
            "longitude": restaurant.longitude,
        },
        "address": address,
        "items": item_snapshot,
        "subtotal": str(subtotal),
        "delivery_fee": str(DELIVERY_FEE),
        "total_amount": str(total_amount),
        "distance_km": quote["distance_km"],
        "estimated_delivery_time": quote["estimated_delivery_time"],
    }
    confirmation_id = signed_snapshot(snapshot)
    quote.update(
        {
            "restaurant_id": restaurant_id,
            "address": address,
            "items": preview_items,
            "subtotal": float(subtotal),
            "delivery_fee": float(DELIVERY_FEE),
            "total_amount": float(total_amount),
            "preview_token": confirmation_id,
            "confirmation_id": confirmation_id,
        }
    )
    return snapshot, pairs, using_cart, restaurant, quote


def preview_order_for_user(
    user: User,
    db: Session,
    address_line: str | None,
    city: str | None,
    pincode: str | None,
    country: str | None = "India",
    items: list[OrderItemIn] | None = None,
) -> OrderPreviewOut:
    _, _, _, _, preview = _build_order_snapshot(
        user, db, address_line, city, pincode, country, items
    )
    return OrderPreviewOut(**preview)


def place_order_for_user(
    user: User,
    db: Session,
    address_line: str | None,
    city: str | None,
    pincode: str | None,
    preview_token: str | None,
    confirmation_id: str | None = None,
    high_value_confirmed: bool = False,
    country: str | None = "India",
    customer_name: str | None = None,
    items: list[OrderItemIn] | None = None,
) -> OrderOut:
    """Revalidate a signed order preview and persist server-priced cart items."""
    try:
        snapshot, pairs, using_cart, restaurant, preview = _build_order_snapshot(
            user, db, address_line, city, pincode, country, items
        )
    except HTTPException as exc:
        if preview_token or confirmation_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "CONFIRMATION_STALE",
                    "message": "Your delivery details or restaurant availability changed. Review the updated order before confirming.",
                },
            ) from exc
        raise
    token = confirmation_id or preview_token
    if not verify_snapshot(snapshot, token):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CONFIRMATION_STALE",
                "message": "Your cart, address, restaurant status, or price changed. Review the updated order before confirming.",
            },
        )
    if preview["total_amount"] > 2000 and not high_value_confirmed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "HIGH_VALUE_CONFIRMATION_REQUIRED",
                "message": "This order exceeds ₹2,000. Confirm the high-value order separately.",
            },
        )

    final_address = ", ".join(
        (
            preview["address"]["address_line"],
            preview["address"]["city"],
            preview["address"]["pincode"],
            preview["address"]["country"],
        )
    )
    order_items = [
        OrderItem(
            dish_id=dish.dish_id,
            quantity=quantity,
            unit_price=Decimal(str(dish.price)),
        )
        for dish, quantity in pairs
    ]
    order = Order(
        order_id=f"ORD-{uuid4().hex[:8].upper()}",
        user_id=user.id,
        restaurant_id=restaurant.restaurant_id,
        customer_name=(customer_name or user.name).strip(),
        customer_address=final_address,
        status=OrderStatus.place.value,
        status_updated_at=datetime.now(timezone.utc),
        total_amount=Decimal(str(preview["total_amount"])),
        estimated_delivery_time=preview["estimated_delivery_time"],
        items=order_items,
    )
    db.add(order)

    if using_cart:
        db.query(CartItem).filter(CartItem.user_id == user.id).delete()

    db.commit()
    db.refresh(order)
    return order_to_out(order)


def cancel_order_for_user(user: User, order_id: str, db: Session) -> OrderOut:
    """Cancel a pending (Placed) order that belongs to the user."""
    order = (
        db.query(Order)
        .filter(Order.order_id == order_id, Order.user_id == user.id)
        .first()
    )
    if not order:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found",
        )
    if order.status != OrderStatus.place.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot cancel an order with status '{order.status}'",
        )

    order.status = OrderStatus.cancel.value
    db.commit()
    db.refresh(order)
    return order_to_out(order)
