import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.auth import get_mcp_user
from app.database import get_db
from app.delivery import (
    CITY_CENTERS,
    SERVICEABLE_CITIES,
    estimate_delivery_eta_minutes,
    normalize_city,
)
from app.models import CartItem, Dish, Order, OrderItem, Restaurant, User
from app.services import (
    add_dish_to_cart,
    build_cart_out,
    cancel_order_for_user,
    order_to_out,
    place_order_for_user,
    preview_order_for_user,
    replace_dish_in_cart,
    remove_dish_from_cart,
    normalize_allergen,
    update_cart_item_qty,
)

router = APIRouter(tags=["MCP"])
logger = logging.getLogger(__name__)

TOOLS = [
    {
        "name": "search_restaurants",
        "description": "Search restaurants by delivery city, name, cuisine, or minimum rating.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Optional name or cuisine keyword"},
                "cuisine": {"type": "string", "description": "Optional cuisine filter"},
                "city": {"type": "string", "description": "Optional delivery city filter"},
                "min_rating": {"type": "number", "description": "Optional minimum rating (0-5)"},
                "veg_only": {"type": "boolean", "description": "Only restaurants with a matching vegetarian dish"},
                "jain_friendly": {"type": "boolean", "description": "Only restaurants with a Jain-friendly vegetarian dish"},
                "max_price": {"type": "number", "exclusiveMinimum": 0},
                "max_eta_minutes": {"type": "integer", "minimum": 1, "maximum": 300},
            },
        },
    },
    {
        "name": "get_menu",
        "description": "Get the menu (dishes and prices) for a restaurant.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "restaurant_id": {"type": "string", "description": "Restaurant ID, e.g. R001"},
            },
            "required": ["restaurant_id"],
        },
    },
    {
        "name": "search_dishes",
        "description": (
            "Search available dishes with cuisine, dietary, Jain, allergen, price, "
            "prep-time, restaurant, and city filters. Saved user diet and allergens "
            "are always enforced."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "city": {"type": "string"},
                "restaurant_id": {"type": "string"},
                "veg_type": {"type": "string", "enum": ["veg", "nonveg", "egg"]},
                "jain_friendly": {"type": "boolean"},
                "exclude_allergen": {"type": "string"},
                "max_price": {"type": "number", "exclusiveMinimum": 0},
                "max_prep_minutes": {"type": "integer", "minimum": 1, "maximum": 300},
                "max_spice_level": {"type": "integer", "minimum": 0, "maximum": 5},
            },
        },
    },
    {
        "name": "find_jain_dish_from_pure_veg_restaurant",
        "description": (
            "Find and add one available Jain-friendly vegetarian dish from an open "
            "restaurant whose available menu contains only vegetarian dishes. "
            "The authenticated user's cart and server-side dish price are enforced."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "city": {
                    "type": "string",
                    "description": "Delivery city to restrict the search to",
                },
            },
            "required": ["city"],
        },
    },
    {
        "name": "get_cart",
        "description": "View the authenticated user's cart with server-calculated totals.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "add_to_cart",
        "description": "Add a dish to the authenticated user's cart. Prices are always looked up by the server.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "dish_id": {"type": "string", "description": "Dish ID, e.g. D0001"},
                "quantity": {"type": "integer", "minimum": 1, "maximum": 20, "default": 1},
            },
            "required": ["dish_id"],
        },
    },
    {
        "name": "remove_from_cart",
        "description": "Remove a dish from the authenticated user's cart.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "dish_id": {"type": "string", "description": "Dish ID to remove"},
            },
            "required": ["dish_id"],
        },
    },
    {
        "name": "update_cart_item",
        "description": "Set the quantity of a dish already in the authenticated user's cart.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "dish_id": {"type": "string"},
                "quantity": {"type": "integer", "minimum": 1, "maximum": 20},
            },
            "required": ["dish_id", "quantity"],
        },
    },
    {
        "name": "replace_cart_item",
        "description": (
            "Replace a cart dish with another available dish from the same restaurant. "
            "The user's saved diet and allergens are enforced by the server."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "old_dish_id": {"type": "string"},
                "new_dish_id": {"type": "string"},
            },
            "required": ["old_dish_id", "new_dish_id"],
        },
    },
    {
        "name": "preview_order",
        "description": "Validate delivery coverage and preview server-calculated totals and ETA before confirmation.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "address_line": {"type": "string", "description": "Street address or building"},
                "city": {"type": "string", "description": "Serviceable delivery city"},
                "pincode": {"type": "string", "description": "6-digit Indian PIN code"},
                "country": {"type": "string", "default": "India"},
            },
            "required": ["address_line", "city", "pincode"],
        },
    },
    {
        "name": "place_order",
        "description": "Place the authenticated user's cart only with a valid server preview token and after user approval.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "address_line": {
                    "type": "string",
                    "description": "Street address or building",
                },
                "city": {"type": "string", "description": "Serviceable delivery city"},
                "pincode": {"type": "string", "description": "6-digit Indian PIN code"},
                "country": {"type": "string", "default": "India"},
                "preview_token": {"type": "string", "description": "Token returned by preview_order"},
                "confirmation_id": {"type": "string", "description": "Expiring confirmation ID returned by preview_order"},
                "high_value_confirmed": {
                    "type": "boolean",
                    "description": "Set true only after the user separately confirms an order above ₹2,000.",
                    "default": False,
                },
            },
            "required": ["address_line", "city", "pincode", "preview_token"],
        },
    },
    {
        "name": "list_my_orders",
        "description": "List all orders belonging to the authenticated user.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_my_usual",
        "description": (
            "Find the authenticated user's most frequently ordered dishes, optionally "
            "at a named restaurant. Use for requests about their usual or past preferences; "
            "this does not add anything to the cart."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "restaurant_name": {
                    "type": "string",
                    "description": "Optional restaurant name to match, e.g. Meghana's",
                },
            },
        },
    },
    {
        "name": "get_order_status",
        "description": "Get the status and details of one order owned by the authenticated user.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "order_id": {"type": "string", "description": "Order ID, e.g. ORD-A1B2C3D4"},
            },
            "required": ["order_id"],
        },
    },
    {
        "name": "cancel_order",
        "description": "Cancel a pending (Placed) order owned by the authenticated user.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "order_id": {"type": "string", "description": "Order ID to cancel, e.g. ORD-A1B2C3D4"},
            },
            "required": ["order_id"],
        },
    },
]

_RESTAURANT_OUTPUT = {
    "type": "object",
    "properties": {
        "restaurant_id": {"type": "string"},
        "name": {"type": "string"},
        "city": {"type": "string"},
        "cuisine": {"type": "string"},
        "rating": {"type": ["number", "null"]},
        "is_open": {"type": "boolean"},
        "delivery_eta_minutes": {"type": ["integer", "null"]},
    },
    "required": ["restaurant_id", "name", "city", "cuisine", "is_open"],
}
_DISH_OUTPUT = {
    "type": "object",
    "properties": {
        "dish_id": {"type": "string"},
        "name": {"type": "string"},
        "price": {"type": "number"},
        "veg_type": {"type": "string"},
        "jain_friendly": {"type": "boolean"},
        "allergens": {"type": "array", "items": {"type": "string"}},
        "prep_minutes": {"type": "integer"},
        "spice_level": {"type": ["integer", "null"]},
        "is_available": {"type": "boolean"},
    },
    "required": ["dish_id", "name", "price", "veg_type", "jain_friendly", "allergens", "prep_minutes", "spice_level", "is_available"],
}
_DISH_SEARCH_OUTPUT = {
    "type": "object",
    "properties": {
        **_DISH_OUTPUT["properties"],
        "restaurant_id": {"type": "string"},
        "restaurant_name": {"type": "string"},
        "city": {"type": "string"},
        "rating": {"type": ["number", "null"]},
    },
    "required": [
        "dish_id",
        "name",
        "restaurant_id",
        "restaurant_name",
        "city",
        "price",
        "veg_type",
        "jain_friendly",
        "allergens",
        "prep_minutes",
    ],
}
_CART_ITEM_OUTPUT = {
    "type": "object",
    "properties": {
        "id": {"type": "integer"},
        "dish_id": {"type": "string"},
        "dish_name": {"type": "string"},
        "restaurant_id": {"type": "string"},
        "unit_price": {"type": "number"},
        "quantity": {"type": "integer"},
        "line_total": {"type": "number"},
    },
    "required": [
        "id", "dish_id", "dish_name", "restaurant_id", "unit_price",
        "quantity", "line_total",
    ],
}
_ORDER_ITEM_OUTPUT = {
    "type": "object",
    "properties": {
        "dish_id": {"type": "string"},
        "dish_name": {"type": "string"},
        "quantity": {"type": "integer"},
        "unit_price": {"type": "number"},
        "line_total": {"type": "number"},
    },
    "required": ["dish_id", "dish_name", "quantity", "unit_price", "line_total"],
}
_ORDER_OUTPUT = {
    "type": "object",
    "properties": {
        "order_id": {"type": "string"},
        "user_id": {"type": "integer"},
        "restaurant_id": {"type": "string"},
        "customer_name": {"type": "string"},
        "customer_address": {"type": "string"},
        "created_at": {"type": "string", "format": "date-time"},
        "status": {
            "type": "string",
            "enum": [
                "Placed", "Accepted", "Preparing", "Out for Delivery",
                "Delivered", "Cancelled",
            ],
        },
        "items": {"type": "array", "items": _ORDER_ITEM_OUTPUT},
        "total_amount": {"type": "number"},
        "estimated_delivery_time": {"type": ["string", "null"]},
    },
    "required": [
        "order_id", "user_id", "restaurant_id", "customer_name",
        "customer_address", "created_at", "status", "items", "total_amount",
    ],
}
_USUAL_OUTPUT = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "dish_id": {"type": "string"},
            "dish_name": {"type": "string"},
            "restaurant_id": {"type": "string"},
            "restaurant_name": {"type": "string"},
            "city": {"type": "string"},
            "quantity_ordered": {"type": "integer"},
            "order_count": {"type": "integer"},
            "last_ordered_at": {"type": "string", "format": "date-time"},
        },
        "required": [
            "dish_id",
            "dish_name",
            "restaurant_id",
            "restaurant_name",
            "city",
            "quantity_ordered",
            "order_count",
            "last_ordered_at",
        ],
    },
}
_CART_OUTPUT = {
    "type": "object",
    "properties": {
        "items": {"type": "array", "items": _CART_ITEM_OUTPUT},
        "restaurant_id": {"type": ["string", "null"]},
        "total_items": {"type": "integer"},
        "subtotal": {"type": "number"},
        "delivery_fee": {"type": "number"},
        "total_amount": {"type": "number"},
    },
    "required": ["items", "total_items", "subtotal", "delivery_fee", "total_amount"],
}
_PREVIEW_OUTPUT = {
    "type": "object",
    "properties": {
        "restaurant_id": {"type": "string"},
        "address": {
            "type": "object",
            "properties": {
                "address_line": {"type": "string"},
                "city": {"type": "string"},
                "pincode": {"type": "string"},
                "country": {"type": "string"},
            },
            "required": ["address_line", "city", "pincode", "country"],
        },
        "items": {"type": "array", "items": _ORDER_ITEM_OUTPUT},
        "subtotal": {"type": "number"},
        "delivery_fee": {"type": "number"},
        "total_amount": {"type": "number"},
        "distance_km": {"type": "number"},
        "estimated_delivery_time": {"type": "string"},
        "preview_token": {"type": "string"},
        "confirmation_id": {"type": "string"},
    },
    "required": [
        "restaurant_id",
        "address",
        "items",
        "subtotal",
        "delivery_fee",
        "total_amount",
        "distance_km",
        "estimated_delivery_time",
        "preview_token",
        "confirmation_id",
    ],
}
_OUTPUT_ITEMS = {
    "search_restaurants": {"type": "array", "items": _RESTAURANT_OUTPUT},
    "search_dishes": {"type": "array", "items": _DISH_SEARCH_OUTPUT},
    "get_menu": {"type": "array", "items": _DISH_OUTPUT},
    "list_my_orders": {"type": "array", "items": _ORDER_OUTPUT},
    "get_my_usual": _USUAL_OUTPUT,
    "get_cart": _CART_OUTPUT,
    "add_to_cart": _CART_OUTPUT,
    "remove_from_cart": _CART_OUTPUT,
    "update_cart_item": _CART_OUTPUT,
    "replace_cart_item": _CART_OUTPUT,
    "preview_order": _PREVIEW_OUTPUT,
    "place_order": _ORDER_OUTPUT,
    "get_order_status": _ORDER_OUTPUT,
    "cancel_order": _ORDER_OUTPUT,
    "find_jain_dish_from_pure_veg_restaurant": {
        "type": "object",
        "properties": {
            "ok": {"type": "boolean"},
            "code": {"type": "string"},
            "dish_name": {"type": "string"},
            "restaurant_name": {"type": "string"},
            "city": {"type": "string"},
            "total_amount": {"type": "number"},
        },
    },
}
for _tool in TOOLS:
    _tool["inputSchema"]["additionalProperties"] = False
    _tool["outputSchema"] = {
        "type": "object",
        "properties": {
            "result": _OUTPUT_ITEMS.get(_tool["name"], {"type": "object"}),
        },
        "required": ["result"],
    }


def _extract_bearer_token(request: Request) -> str | None:
    header = request.headers.get("Authorization", "")
    parts = header.split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    return None


def _run_tool(name: str, args: dict, current_user: User, db: Session):
    """Execute one MCP tool scoped strictly to current_user."""
    if name == "search_restaurants":
        query = db.query(Restaurant)
        keyword = args.get("query")
        cuisine = args.get("cuisine")
        city = args.get("city")
        min_rating = args.get("min_rating")
        veg_only = bool(args.get("veg_only")) or current_user.diet_preference in {
            "veg",
            "jain",
        }
        jain_friendly = bool(args.get("jain_friendly")) or (
            current_user.diet_preference == "jain"
        )
        max_price = args.get("max_price")
        max_eta_minutes = args.get("max_eta_minutes")
        city_name = normalize_city(str(city)) if city else None

        if city:
            query = query.filter(Restaurant.city == city_name)
        if keyword:
            pattern = f"%{str(keyword).strip()}%"
            query = query.filter(
                or_(Restaurant.name.ilike(pattern), Restaurant.cuisine.ilike(pattern))
            )
        if cuisine:
            query = query.filter(Restaurant.cuisine.ilike(f"%{str(cuisine).strip()}%"))
        if min_rating is not None:
            query = query.filter(Restaurant.rating >= float(min_rating))

        restaurants = query.order_by(Restaurant.rating.desc()).limit(50).all()
        results = []
        blocked_allergens = {
            normalize_allergen(value) for value in (current_user.allergens or [])
        }
        for restaurant in restaurants:
            dish_query = db.query(Dish).filter(
                Dish.restaurant_id == restaurant.restaurant_id,
                Dish.is_available.is_(True),
            )
            if veg_only:
                dish_query = dish_query.filter(func.lower(Dish.veg_type) == "veg")
            if jain_friendly:
                dish_query = dish_query.filter(
                    func.lower(Dish.veg_type) == "veg",
                    Dish.jain_friendly.is_(True),
                )
            if max_price is not None:
                dish_query = dish_query.filter(Dish.price <= float(max_price))
            dishes = dish_query.order_by(Dish.prep_minutes).all()
            dishes = [
                dish
                for dish in dishes
                if not blocked_allergens.intersection(
                    normalize_allergen(allergen)
                    for allergen in (dish.allergens or [])
                )
            ]
            if (veg_only or jain_friendly or max_price is not None) and not dishes:
                continue
            eta = None
            if city_name in CITY_CENTERS and dishes and restaurant.is_open:
                eta = estimate_delivery_eta_minutes(
                    restaurant,
                    min(dish.prep_minutes for dish in dishes),
                    city_name,
                )
            if max_eta_minutes is not None and (
                eta is None or eta > int(max_eta_minutes)
            ):
                continue
            results.append(
                {
                    "restaurant_id": restaurant.restaurant_id,
                    "name": restaurant.name,
                    "city": restaurant.city,
                    "cuisine": restaurant.cuisine,
                    "rating": restaurant.rating,
                    "is_open": restaurant.is_open,
                    "delivery_eta_minutes": eta,
                }
            )
        if max_eta_minutes is not None and city_name not in SERVICEABLE_CITIES:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "CITY_REQUIRED",
                    "message": "A serviceable city is required to filter by delivery ETA.",
                    "serviceable_cities": list(SERVICEABLE_CITIES),
                },
            )
        return results

    if name == "get_menu":
        restaurant_id = str(args.get("restaurant_id", "")).strip()
        restaurant = (
            db.query(Restaurant)
            .filter(Restaurant.restaurant_id == restaurant_id)
            .first()
        )
        if not restaurant:
            raise HTTPException(status_code=404, detail="Restaurant not found")
        dishes = db.query(Dish).filter(Dish.restaurant_id == restaurant_id).all()
        return [
            {
                "dish_id": d.dish_id,
                "name": d.name,
                "price": float(d.price),
                "veg_type": d.veg_type,
                "jain_friendly": d.jain_friendly,
                "allergens": d.allergens or [],
                "prep_minutes": d.prep_minutes,
                "is_available": d.is_available,
            }
            for d in dishes
        ]

    if name == "search_dishes":
        query = db.query(Dish, Restaurant).join(
            Restaurant, Restaurant.restaurant_id == Dish.restaurant_id
        ).filter(
            Dish.is_available.is_(True),
            Restaurant.is_open.is_(True),
        )
        city = args.get("city")
        if city:
            query = query.filter(Restaurant.city == normalize_city(str(city)))
        if args.get("restaurant_id"):
            query = query.filter(Dish.restaurant_id == str(args["restaurant_id"]))
        if args.get("query"):
            query = query.filter(Dish.name.ilike(f"%{str(args['query']).strip()}%"))

        veg_type = args.get("veg_type")
        profile_diet = current_user.diet_preference or "any"
        if profile_diet in {"veg", "jain"}:
            veg_type = "veg"
        if veg_type:
            query = query.filter(func.lower(Dish.veg_type) == str(veg_type).casefold())
        if args.get("jain_friendly") or profile_diet == "jain":
            query = query.filter(Dish.jain_friendly.is_(True))
        if args.get("max_price") is not None:
            query = query.filter(Dish.price <= float(args["max_price"]))
        elif current_user.default_budget:
            query = query.filter(Dish.price <= float(current_user.default_budget))
        if args.get("max_prep_minutes") is not None:
            query = query.filter(Dish.prep_minutes <= int(args["max_prep_minutes"]))
        if args.get("max_spice_level") is not None:
            query = query.filter(
                Dish.spice_level <= int(args["max_spice_level"])
            )

        blocked_allergens = {
            normalize_allergen(value) for value in (current_user.allergens or [])
        }
        requested_exclusion = normalize_allergen(
            str(args.get("exclude_allergen", ""))
        )
        if requested_exclusion:
            blocked_allergens.add(requested_exclusion)
        matches = []
        for dish, restaurant in query.order_by(
            Dish.rating.desc(), Dish.price.asc(), Dish.dish_id
        ).limit(100).all():
            dish_allergens = {
                normalize_allergen(allergen) for allergen in (dish.allergens or [])
            }
            if blocked_allergens.intersection(dish_allergens):
                continue
            matches.append(
                {
                    "dish_id": dish.dish_id,
                    "name": dish.name,
                    "restaurant_id": restaurant.restaurant_id,
                    "restaurant_name": restaurant.name,
                    "city": restaurant.city,
                    "price": float(dish.price),
                    "veg_type": dish.veg_type,
                    "jain_friendly": dish.jain_friendly,
                    "allergens": dish.allergens or [],
                    "prep_minutes": dish.prep_minutes,
                    "spice_level": dish.spice_level,
                    "rating": dish.rating,
                }
            )
        return matches

    if name == "find_jain_dish_from_pure_veg_restaurant":
        city = normalize_city(str(args.get("city", "")))
        non_veg_available_dish = (
            select(Dish.dish_id)
            .where(
                Dish.restaurant_id == Restaurant.restaurant_id,
                Dish.is_available.is_(True),
                func.lower(Dish.veg_type) != "veg",
            )
            .correlate(Restaurant)
            .exists()
        )
        candidate = (
            db.query(Dish, Restaurant)
            .join(Restaurant, Restaurant.restaurant_id == Dish.restaurant_id)
            .filter(
                Restaurant.city == city,
                Restaurant.is_open.is_(True),
                Dish.is_available.is_(True),
                func.lower(Dish.veg_type) == "veg",
                Dish.jain_friendly.is_(True),
                ~non_veg_available_dish,
            )
            .order_by(Restaurant.rating.desc(), Dish.rating.desc(), Dish.name.asc())
            .first()
        )
        if candidate is None:
            return {
                "code": "NO_MATCHING_JAIN_DISH",
                "city": city,
            }

        dish, restaurant = candidate
        existing_restaurant_id = (
            db.query(Dish.restaurant_id)
            .join(CartItem, CartItem.dish_id == Dish.dish_id)
            .filter(CartItem.user_id == current_user.id)
            .first()
        )
        if (
            existing_restaurant_id
            and existing_restaurant_id[0] != restaurant.restaurant_id
        ):
            return {
                "code": "CART_RESTAURANT_CONFLICT",
                "city": city,
            }

        cart = add_dish_to_cart(current_user.id, dish.dish_id, 1, db)
        return {
            "ok": True,
            "dish_name": dish.name,
            "restaurant_name": restaurant.name,
            "city": restaurant.city,
            "total_amount": cart.total_amount,
        }

    if name == "get_cart":
        return build_cart_out(current_user.id, db).model_dump(mode="json")

    if name == "add_to_cart":
        dish_id = str(args.get("dish_id", "")).strip()
        quantity = int(args.get("quantity", 1))
        return add_dish_to_cart(current_user.id, dish_id, quantity, db).model_dump(
            mode="json"
        )

    if name == "remove_from_cart":
        dish_id = str(args.get("dish_id", "")).strip()
        return remove_dish_from_cart(current_user.id, dish_id, db).model_dump(mode="json")

    if name == "update_cart_item":
        return update_cart_item_qty(
            current_user.id,
            str(args.get("dish_id", "")).strip(),
            int(args.get("quantity", 0)),
            db,
        ).model_dump(mode="json")

    if name == "replace_cart_item":
        return replace_dish_in_cart(
            current_user.id,
            str(args.get("old_dish_id", "")).strip(),
            str(args.get("new_dish_id", "")).strip(),
            db,
        ).model_dump(mode="json")

    if name == "preview_order":
        preview = preview_order_for_user(
            user=current_user,
            db=db,
            address_line=args.get("address_line"),
            city=args.get("city"),
            pincode=args.get("pincode"),
            country=args.get("country", "India"),
        )
        return preview.model_dump(mode="json")

    if name == "place_order":
        return place_order_for_user(
            user=current_user,
            db=db,
            address_line=args.get("address_line"),
            city=args.get("city"),
            pincode=args.get("pincode"),
            country=args.get("country", "India"),
            preview_token=args.get("preview_token") or args.get("confirmation_id"),
            confirmation_id=args.get("confirmation_id"),
            high_value_confirmed=bool(args.get("high_value_confirmed")),
        ).model_dump(mode="json")

    if name == "list_my_orders":
        orders = (
            db.query(Order)
            .filter(Order.user_id == current_user.id)
            .order_by(Order.created_at.desc())
            .all()
        )
        return [order_to_out(o).model_dump(mode="json") for o in orders]

    if name == "get_my_usual":
        query = (
            db.query(
                Dish.dish_id,
                Dish.name.label("dish_name"),
                Restaurant.restaurant_id,
                Restaurant.name.label("restaurant_name"),
                Restaurant.city,
                Restaurant.is_open.label("restaurant_is_open"),
                func.sum(OrderItem.quantity).label("quantity_ordered"),
                func.count(func.distinct(Order.order_id)).label("order_count"),
                func.max(Order.created_at).label("last_ordered_at"),
            )
            .join(Order, Order.order_id == OrderItem.order_id)
            .join(Dish, Dish.dish_id == OrderItem.dish_id)
            .join(Restaurant, Restaurant.restaurant_id == Order.restaurant_id)
            .filter(Order.user_id == current_user.id)
        )
        restaurant_name = str(args.get("restaurant_name", "")).strip()
        if restaurant_name:
            query = query.filter(Restaurant.name.ilike(f"%{restaurant_name}%"))
        rows = (
            query.group_by(
                Dish.dish_id,
                Dish.name,
                Restaurant.restaurant_id,
                Restaurant.name,
                Restaurant.city,
                Restaurant.is_open,
            )
            .order_by(
                func.count(func.distinct(Order.order_id)).desc(),
                func.max(Order.created_at).desc(),
                Dish.name.asc(),
            )
            .limit(50)
            .all()
        )
        blocked_allergens = {
            normalize_allergen(value) for value in (current_user.allergens or [])
        }
        preferences = []
        for row in rows:
            dish = db.get(Dish, row.dish_id)
            if dish is None or not dish.is_available or not row.restaurant_is_open:
                continue
            if (
                current_user.diet_preference in {"veg", "jain"}
                and dish.veg_type.lower() != "veg"
            ):
                continue
            if current_user.diet_preference == "jain" and not dish.jain_friendly:
                continue
            if blocked_allergens.intersection(
                normalize_allergen(value) for value in (dish.allergens or [])
            ):
                continue
            preferences.append(
                {
                    "dish_id": row.dish_id,
                    "dish_name": row.dish_name,
                    "restaurant_id": row.restaurant_id,
                    "restaurant_name": row.restaurant_name,
                    "city": row.city,
                    "quantity_ordered": int(row.quantity_ordered),
                    "order_count": int(row.order_count),
                    "last_ordered_at": row.last_ordered_at.isoformat(),
                }
            )
            if len(preferences) == 10:
                break
        return preferences

    if name == "get_order_status":
        order_id = str(args.get("order_id", "")).strip()
        order = (
            db.query(Order)
            .filter(Order.order_id == order_id, Order.user_id == current_user.id)
            .first()
        )
        if not order:
            raise HTTPException(status_code=404, detail="Order not found")
        return order_to_out(order).model_dump(mode="json")

    if name == "cancel_order":
        order_id = str(args.get("order_id", "")).strip()
        return cancel_order_for_user(current_user, order_id, db).model_dump(mode="json")

    raise HTTPException(status_code=400, detail=f"Unknown tool: {name}")


@router.post("/mcp")
async def mcp_endpoint(request: Request, db: Session = Depends(get_db)):
    """Streamable HTTP MCP endpoint authenticated by per-user MCP bearer token."""
    raw_token = _extract_bearer_token(request)
    current_user = get_mcp_user(raw_token or "", db)
    if not current_user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or revoked MCP bearer token",
        )

    try:
        body = await request.json()
    except Exception:
        return JSONResponse(
            status_code=400,
            content={
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": "Invalid JSON"},
            },
        )

    msg_id = body.get("id")
    method = body.get("method")
    params = body.get("params") or {}

    if method == "notifications/initialized":
        return Response(status_code=status.HTTP_202_ACCEPTED)

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": "2025-03-26",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "twiggy-genie-mcp", "version": "1.0.0"},
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}

    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {"tools": TOOLS},
        }

    if method == "tools/call":
        tool_name = params.get("name", "")
        tool_args = params.get("arguments") or {}
        try:
            data = _run_tool(tool_name, tool_args, current_user, db)
            structured_result = {"result": data}
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(data, indent=2)}],
                    "structuredContent": structured_result,
                    "isError": False,
                },
            }
        except HTTPException as exc:
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                json.dumps(exc.detail)
                                if isinstance(exc.detail, dict)
                                else str(exc.detail)
                            ),
                        }
                    ],
                    "isError": True,
                },
            }
        except Exception:
            logger.exception("MCP tool execution failed: tool=%s", tool_name)
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [
                        {"type": "text", "text": "Tool execution failed unexpectedly."}
                    ],
                    "isError": True,
                },
            }

    return {
        "jsonrpc": "2.0",
        "id": msg_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }
