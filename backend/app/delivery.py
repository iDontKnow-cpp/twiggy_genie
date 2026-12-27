"""Shared delivery validation, distance estimation, and checkout snapshots."""

import base64
import hashlib
import hmac
import json
import math
import os
import re
from collections.abc import Callable
from typing import Any

from fastapi import HTTPException, status

SERVICEABLE_CITIES = (
    "Bengaluru",
    "Mumbai",
    "Delhi",
    "Hyderabad",
    "Chennai",
    "Pune",
)

CITY_ALIASES = {
    "bangalore": "Bengaluru",
    "bengaluru": "Bengaluru",
    "bombay": "Mumbai",
    "mumbai": "Mumbai",
    "delhi": "Delhi",
    "new delhi": "Delhi",
    "hyderabad": "Hyderabad",
    "chennai": "Chennai",
    "madras": "Chennai",
    "pune": "Pune",
    "hospet": "Hosapete",
    "hosapete": "Hosapete",
}

CITY_CENTERS = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}

PINCODE_PREFIX_CITIES = {
    "560": "Bengaluru",
    "400": "Mumbai",
    "110": "Delhi",
    "500": "Hyderabad",
    "411": "Pune",
    "600": "Chennai",
}

PINCODE_PATTERN = re.compile(r"^[1-9][0-9]{5}$")
AMBIGUOUS_LOCALITY_PATTERN = re.compile(
    r"\b(layout|sector|road|street|nagar|colony|area|phase|block|cross|"
    r"extension|locality|vihar|peta|puram)\b",
    re.IGNORECASE,
)

DistanceAdapter = Callable[[float, float, float, float], float]


def _delivery_error(
    code: str,
    message: str,
    *,
    status_code: int = status.HTTP_422_UNPROCESSABLE_CONTENT,
    serviceable_cities: tuple[str, ...] | None = None,
) -> HTTPException:
    detail: dict[str, Any] = {"code": code, "message": message}
    if serviceable_cities is not None:
        detail["serviceable_cities"] = list(serviceable_cities)
    return HTTPException(status_code=status_code, detail=detail)


def normalize_city(city: str | None) -> str:
    value = (city or "").strip()
    return CITY_ALIASES.get(value.casefold(), value.title())


def normalize_delivery_address(
    address_line: str | None,
    city: str | None,
    pincode: str | None,
    country: str | None = "India",
    serviceable_cities: tuple[str, ...] = SERVICEABLE_CITIES,
) -> dict[str, str]:
    line = (address_line or "").strip()
    if not line:
        raise _delivery_error("ADDRESS_REQUIRED", "Enter a delivery address.")

    raw_city = (city or "").strip()
    if not raw_city or AMBIGUOUS_LOCALITY_PATTERN.search(raw_city):
        raise _delivery_error(
            "CITY_REQUIRED",
            "Enter a city name, not only a neighbourhood or locality.",
        )

    normalized_city = normalize_city(raw_city)
    supported = {normalize_city(name) for name in serviceable_cities}
    if normalized_city not in supported:
        raise _delivery_error(
            "UNSUPPORTED_CITY",
            f"Delivery is available only in: {', '.join(serviceable_cities)}.",
            serviceable_cities=serviceable_cities,
        )

    normalized_pincode = (pincode or "").strip()
    if not PINCODE_PATTERN.fullmatch(normalized_pincode):
        raise _delivery_error("INVALID_PINCODE", "Enter a valid 6-digit Indian PIN code.")

    hinted_city = PINCODE_PREFIX_CITIES.get(normalized_pincode[:3])
    if hinted_city and hinted_city != normalized_city:
        raise _delivery_error(
            "PINCODE_CITY_MISMATCH",
            f"This PIN code prefix is associated with {hinted_city}; check the city and PIN code.",
        )

    normalized_country = (country or "").strip()
    if normalized_country.casefold() != "india":
        raise _delivery_error("UNSUPPORTED_COUNTRY", "Delivery is currently available in India only.")

    return {
        "address_line": line,
        "city": normalized_city,
        "pincode": normalized_pincode,
        "country": "India",
    }


def haversine_distance_km(
    origin_lat: float,
    origin_lng: float,
    destination_lat: float,
    destination_lng: float,
) -> float:
    radius_km = 6371.0
    lat1, lat2 = math.radians(origin_lat), math.radians(destination_lat)
    delta_lat = math.radians(destination_lat - origin_lat)
    delta_lng = math.radians(destination_lng - origin_lng)
    a = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(delta_lng / 2) ** 2
    )
    return radius_km * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def build_delivery_quote(
    restaurant: Any,
    dishes_and_quantities: list[tuple[Any, int]],
    address: dict[str, str],
    distance_adapter: DistanceAdapter = haversine_distance_km,
) -> dict[str, Any]:
    restaurant_city = normalize_city(restaurant.city)
    if not restaurant.is_open:
        raise _delivery_error(
            "RESTAURANT_CLOSED",
            f"{restaurant.name} is currently closed and cannot accept orders.",
            status_code=status.HTTP_409_CONFLICT,
        )
    if address["city"] != restaurant_city:
        raise _delivery_error(
            "OUT_OF_CITY_DELIVERY",
            f"This restaurant delivers only in {restaurant_city}.",
            status_code=status.HTTP_409_CONFLICT,
        )

    restaurant_lat = restaurant.latitude
    restaurant_lng = restaurant.longitude
    customer_lat, customer_lng = CITY_CENTERS[address["city"]]
    if restaurant_lat is None or restaurant_lng is None:
        raise _delivery_error(
            "RESTAURANT_LOCATION_UNAVAILABLE",
            "Delivery distance cannot be estimated for this restaurant.",
            status_code=status.HTTP_409_CONFLICT,
        )

    straight_line_km = distance_adapter(
        float(restaurant_lat),
        float(restaurant_lng),
        customer_lat,
        customer_lng,
    )
    road_distance_km = straight_line_km * 1.3
    prep_minutes = max(
        (int(dish.prep_minutes or 0) for dish, _ in dishes_and_quantities),
        default=0,
    )
    travel_minutes = math.ceil(road_distance_km / 18 * 60)
    eta_minutes = prep_minutes + travel_minutes + 4

    return {
        "distance_km": round(road_distance_km, 2),
        "prep_minutes": prep_minutes,
        "estimated_delivery_time": f"{eta_minutes} mins",
        "restaurant_city": restaurant_city,
    }


def signed_snapshot(snapshot: dict[str, Any]) -> str:
    secret = os.getenv("ORDER_SNAPSHOT_SECRET") or os.getenv("DATABASE_URL")
    if not secret:
        raise RuntimeError("ORDER_SNAPSHOT_SECRET or DATABASE_URL must be configured.")
    payload = json.dumps(snapshot, sort_keys=True, separators=(",", ":")).encode("utf-8")
    signature = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).digest()
    return ".".join(
        (
            base64.urlsafe_b64encode(payload).decode("ascii").rstrip("="),
            base64.urlsafe_b64encode(signature).decode("ascii").rstrip("="),
        )
    )


def verify_snapshot(snapshot: dict[str, Any], token: str | None) -> bool:
    return bool(token) and hmac.compare_digest(signed_snapshot(snapshot), token or "")
