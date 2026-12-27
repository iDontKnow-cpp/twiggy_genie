import json

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.auth import get_mcp_user
from app.database import get_db
from app.delivery import normalize_city
from app.models import CartItem, Dish, Order, Restaurant, User
from app.services import (
    add_dish_to_cart,
    build_cart_out,
    cancel_order_for_user,
    order_to_out,
    place_order_for_user,
    preview_order_for_user,
    remove_dish_from_cart,
)

router = APIRouter(tags=["MCP"])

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

        if city:
            query = query.filter(Restaurant.city == normalize_city(str(city)))
        if keyword:
            pattern = f"%{str(keyword).strip()}%"
            query = query.filter(
                or_(Restaurant.name.ilike(pattern), Restaurant.cuisine.ilike(pattern))
            )
        if cuisine:
            query = query.filter(Restaurant.cuisine.ilike(f"%{str(cuisine).strip()}%"))
        if min_rating is not None:
            query = query.filter(Restaurant.rating >= float(min_rating))

        rows = query.order_by(Restaurant.rating.desc()).limit(20).all()
        return [
            {
                "restaurant_id": r.restaurant_id,
                "name": r.name,
                "city": r.city,
                "cuisine": r.cuisine,
                "rating": r.rating,
                "is_open": r.is_open,
            }
            for r in rows
        ]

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
                "is_available": d.is_available,
            }
            for d in dishes
        ]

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
            preview_token=args.get("preview_token"),
        ).model_dump(mode="json")

    if name == "list_my_orders":
        orders = (
            db.query(Order)
            .filter(Order.user_id == current_user.id)
            .order_by(Order.created_at.desc())
            .all()
        )
        return [order_to_out(o).model_dump(mode="json") for o in orders]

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
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(data, indent=2)}],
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
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": f"Tool error: {exc}"}],
                    "isError": True,
                },
            }

    return {
        "jsonrpc": "2.0",
        "id": msg_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }
