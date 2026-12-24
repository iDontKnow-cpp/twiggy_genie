from decimal import Decimal
from uuid import uuid4

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models import CartItem, Dish, Order, OrderItem, Restaurant, User
from app.schemas import CartItemOut, CartOut, OrderItemIn, OrderItemOut, OrderOut, OrderStatus

DELIVERY_FEE = Decimal("40.00")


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

    row.quantity = quantity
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


def place_order_for_user(
    user: User,
    db: Session,
    customer_name: str | None = None,
    customer_address: str | None = None,
    items: list[OrderItemIn] | None = None,
) -> OrderOut:
    """
    Create an order for the logged-in user.
    All dish prices and totals are calculated on the server from the Dish table.
    """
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
            pairs.append((row.dish, row.quantity))
    else:
        for req_item in items:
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
            pairs.append((dish, req_item.quantity))

    # Ensure every dish belongs to the same restaurant.
    restaurant_id = pairs[0][0].restaurant_id
    for dish, _ in pairs:
        if dish.restaurant_id != restaurant_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="All dishes in an order must be from the same restaurant",
            )

    restaurant = (
        db.query(Restaurant)
        .filter(Restaurant.restaurant_id == restaurant_id)
        .first()
    )
    est_time = "30-40 mins"
    if restaurant and restaurant.prep_minutes:
        est_time = f"{restaurant.prep_minutes + 15}-{restaurant.prep_minutes + 25} mins"

    subtotal = Decimal("0.00")
    order_items: list[OrderItem] = []
    for dish, qty in pairs:
        price = Decimal(str(dish.price))
        subtotal += price * qty
        order_items.append(
            OrderItem(dish_id=dish.dish_id, quantity=qty, unit_price=price)
        )

    total_amount = subtotal + DELIVERY_FEE
    final_name = (customer_name or user.name).strip()
    final_address = (customer_address or user.address or "Default Address").strip()

    order = Order(
        order_id=f"ORD-{uuid4().hex[:8].upper()}",
        user_id=user.id,
        restaurant_id=restaurant_id,
        customer_name=final_name,
        customer_address=final_address,
        status=OrderStatus.place.value,
        total_amount=total_amount,
        estimated_delivery_time=est_time,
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
