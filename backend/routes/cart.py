from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import User
from app.schemas import CartItemAdd, CartItemUpdate, CartOut
from app.services import (
    add_dish_to_cart,
    build_cart_out,
    clear_cart_for_user,
    remove_dish_from_cart,
    update_cart_item_qty,
)

router = APIRouter(prefix="/api/cart", tags=["Cart"])


@router.get("", response_model=CartOut)
def get_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return build_cart_out(current_user.id, db)


@router.post("/items", response_model=CartOut)
def add_to_cart(
    payload: CartItemAdd,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return add_dish_to_cart(current_user.id, payload.dish_id, payload.quantity, db)


@router.patch("/items/{dish_id}", response_model=CartOut)
def update_cart_item(
    dish_id: str,
    payload: CartItemUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return update_cart_item_qty(current_user.id, dish_id, payload.quantity, db)


@router.delete("/items/{dish_id}", response_model=CartOut)
def remove_from_cart(
    dish_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return remove_dish_from_cart(current_user.id, dish_id, db)


@router.delete("", response_model=CartOut)
def clear_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return clear_cart_for_user(current_user.id, db)
