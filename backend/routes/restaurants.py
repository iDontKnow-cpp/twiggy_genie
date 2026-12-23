from fastapi import APIRouter, HTTPException
from app.database import load_restaurants, load_dishes

router = APIRouter(prefix="/api", tags=["Restaurants"])


@router.get("/restaurants")
def get_restaurants():
    return load_restaurants()


@router.get("/restaurants/{restaurant_id}/menu")
def get_menu(restaurant_id: str):
    restaurants = load_restaurants()
    if not any(r["restaurant_id"] == restaurant_id for r in restaurants):
        raise HTTPException(status_code=404, detail="Restaurant not found")

    dishes = load_dishes()
    return [d for d in dishes if d["restaurant_id"] == restaurant_id]