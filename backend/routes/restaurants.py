from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Dish, Restaurant
from app.schemas import DishOut, RestaurantOut

router = APIRouter(prefix="/api", tags=["Restaurants"])


@router.get("/restaurants", response_model=list[RestaurantOut])
def get_restaurants(
    q: str | None = Query(default=None, description="Search by restaurant name or cuisine"),
    cuisine: str | None = Query(default=None, description="Filter by cuisine"),
    db: Session = Depends(get_db),
):
    query = db.query(Restaurant)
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
    return query.order_by(Restaurant.rating.desc()).all()


@router.get("/restaurants/{restaurant_id}/menu", response_model=list[DishOut])
def get_menu(restaurant_id: str, db: Session = Depends(get_db)):
    restaurant = (
        db.query(Restaurant)
        .filter(Restaurant.restaurant_id == restaurant_id)
        .first()
    )
    if not restaurant:
        raise HTTPException(status_code=404, detail="Restaurant not found")

    return db.query(Dish).filter(Dish.restaurant_id == restaurant_id).all()
