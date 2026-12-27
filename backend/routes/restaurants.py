from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.delivery import normalize_delivery_address
from app.models import Dish, Restaurant
from app.schemas import DishOut, RestaurantOut

router = APIRouter(prefix="/api", tags=["Restaurants"])


@router.get("/restaurants", response_model=list[RestaurantOut])
def get_restaurants(
    q: str | None = Query(default=None, description="Search by restaurant name or cuisine"),
    cuisine: str | None = Query(default=None, description="Filter by cuisine"),
    address_line: str | None = Query(default=None, max_length=500),
    city: str | None = Query(default=None, max_length=100),
    pincode: str | None = Query(default=None, max_length=20),
    db: Session = Depends(get_db),
):
    query = db.query(Restaurant)
    if address_line is not None or city is not None or pincode is not None:
        address = normalize_delivery_address(address_line, city, pincode)
        query = query.filter(Restaurant.city == address["city"])
    if q:
        pattern = f"%{q.strip()}%"
        query = query.filter(
            or_(
                Restaurant.name.ilike(pattern),
                Restaurant.cuisine.ilike(pattern),
                Restaurant.city.ilike(pattern),
            )
        )
    if cuisine:
        query = query.filter(Restaurant.cuisine.ilike(f"%{cuisine.strip()}%"))
    return query.order_by(Restaurant.rating.desc(), Restaurant.restaurant_id).all()


@router.get("/restaurants/{restaurant_id}/menu", response_model=list[DishOut])
def get_menu(restaurant_id: str, db: Session = Depends(get_db)):
    restaurant = (
        db.query(Restaurant)
        .filter(Restaurant.restaurant_id == restaurant_id)
        .first()
    )
    if not restaurant:
        raise HTTPException(status_code=404, detail="Restaurant not found")

    dishes = (
        db.query(Dish)
        .filter(Dish.restaurant_id == restaurant_id)
        .order_by(Dish.name, Dish.price, Dish.dish_id)
        .all()
    )
    unique_dishes = []
    seen = set()
    for dish in dishes:
        menu_identity = (
            dish.name,
            dish.price,
            dish.prep_minutes,
            dish.veg_type,
            dish.jain_friendly,
            tuple(dish.allergens or []),
            dish.is_available,
        )
        if menu_identity not in seen:
            seen.add(menu_identity)
            unique_dishes.append(dish)
    return unique_dishes
