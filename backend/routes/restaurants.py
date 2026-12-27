from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.delivery import (
    CITY_CENTERS,
    SERVICEABLE_CITIES,
    estimate_delivery_eta_minutes,
    normalize_city,
    normalize_delivery_address,
)
from app.models import Dish, Restaurant
from app.schemas import DishOut, RestaurantOut

router = APIRouter(prefix="/api", tags=["Restaurants"])


@router.get("/restaurants", response_model=list[RestaurantOut])
def get_restaurants(
    q: str | None = Query(default=None, description="Search by restaurant name or cuisine"),
    cuisine: str | None = Query(default=None, description="Filter by cuisine"),
    veg_only: bool | None = Query(default=None),
    jain_friendly: bool = Query(default=False),
    max_price: float | None = Query(default=None, gt=0),
    min_rating: float | None = Query(default=None, ge=0, le=5),
    max_eta_minutes: int | None = Query(default=None, gt=0, le=300),
    address_line: str | None = Query(default=None, max_length=500),
    city: str | None = Query(default=None, max_length=100),
    pincode: str | None = Query(default=None, max_length=20),
    db: Session = Depends(get_db),
):
    query = db.query(Restaurant)
    delivery_city = None
    if address_line is not None or city is not None or pincode is not None:
        if address_line is not None or pincode is not None:
            address = normalize_delivery_address(address_line, city, pincode)
            delivery_city = address["city"]
        elif city:
            delivery_city = normalize_city(city)
            if delivery_city not in SERVICEABLE_CITIES:
                delivery_city = None
                normalize_delivery_address("catalog search", city, "560001")
        query = query.filter(Restaurant.city == delivery_city)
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
    if min_rating is not None:
        query = query.filter(Restaurant.rating >= min_rating)

    matching_dishes = db.query(Dish.restaurant_id, Dish.prep_minutes)
    if veg_only:
        matching_dishes = matching_dishes.filter(func.lower(Dish.veg_type) == "veg")
    if jain_friendly:
        matching_dishes = matching_dishes.filter(
            Dish.jain_friendly.is_(True),
            func.lower(Dish.veg_type) == "veg",
        )
    if max_price is not None:
        matching_dishes = matching_dishes.filter(Dish.price <= max_price)
    if veg_only or jain_friendly or max_price is not None or max_eta_minutes is not None:
        matching_dishes = matching_dishes.filter(Dish.is_available.is_(True))
        query = query.filter(
            Restaurant.restaurant_id.in_(
                matching_dishes.with_entities(Dish.restaurant_id).distinct()
            )
        )

    restaurants = query.order_by(
        Restaurant.rating.desc(), Restaurant.restaurant_id
    ).all()
    eta_by_restaurant: dict[str, int] = {}
    if delivery_city and delivery_city in CITY_CENTERS:
        prep_times = (
            matching_dishes.with_entities(
                Dish.restaurant_id,
                func.min(Dish.prep_minutes),
            )
            .group_by(Dish.restaurant_id)
            .all()
        )
        restaurant_by_id = {restaurant.restaurant_id: restaurant for restaurant in restaurants}
        for restaurant_id, prep_minutes in prep_times:
            restaurant = restaurant_by_id.get(restaurant_id)
            if restaurant is None or not restaurant.is_open:
                continue
            eta_by_restaurant[restaurant_id] = estimate_delivery_eta_minutes(
                restaurant,
                prep_minutes or 0,
                delivery_city,
            )
        if max_eta_minutes is not None:
            restaurants = [
                restaurant
                for restaurant in restaurants
                if eta_by_restaurant.get(restaurant.restaurant_id, 10**9)
                <= max_eta_minutes
            ]
    elif max_eta_minutes is not None:
        from fastapi import HTTPException, status

        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "CITY_REQUIRED",
                "message": "A serviceable city is required to filter by delivery ETA.",
                "serviceable_cities": list(SERVICEABLE_CITIES),
            },
        )

    return [
        {
            "restaurant_id": restaurant.restaurant_id,
            "name": restaurant.name,
            "city": restaurant.city,
            "cuisine": restaurant.cuisine,
            "rating": restaurant.rating,
            "is_open": restaurant.is_open,
            "delivery_eta_minutes": eta_by_restaurant.get(restaurant.restaurant_id),
        }
        for restaurant in restaurants
    ]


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
