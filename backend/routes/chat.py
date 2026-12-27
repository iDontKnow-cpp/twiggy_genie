import asyncio
import json
import logging
import os
import re
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.agent import resume_agent, run_agent, stream_agent
from app.auth import get_current_user
from app.database import get_db
from app.delivery import normalize_city, normalize_delivery_address
from app.guardrails import check_user_input
from app.models import Dish, Restaurant, User

router = APIRouter(prefix="/api/chat", tags=["Chat"])
logger = logging.getLogger(__name__)
CHAT_STREAM_HEARTBEAT_SECONDS = 15


def _chat_error_details(error: Exception) -> dict:
    """Return actionable, secret-redacted diagnostics suitable for the chat UI."""
    raw_message = str(error)
    message = raw_message
    google_api_key = os.getenv("GOOGLE_API_KEY")
    if google_api_key:
        message = message.replace(google_api_key, "[REDACTED_API_KEY]")
    message = re.sub(r"AIza[0-9A-Za-z_-]{20,}", "[REDACTED_API_KEY]", message)
    message = re.sub(r"twg_[0-9A-Za-z_-]+", "[REDACTED_TOKEN]", message)
    message = re.sub(
        r"(?i)(authorization\s*[:=]\s*bearer\s+)[^\s,}\"']+",
        r"\1[REDACTED]",
        message,
    )
    message = re.sub(
        r"(?i)((?:postgres(?:ql)?(?:\+\w+)?://)[^:/\s@]+:)[^@\s]+(@)",
        r"\1[REDACTED]\2",
        message,
    )[:1200]

    status_match = re.search(r"\b([45]\d{2})\b", message)
    code_match = re.search(
        r"\b(API_KEY_INVALID|RESOURCE_EXHAUSTED|PERMISSION_DENIED|"
        r"UNAUTHENTICATED|NOT_FOUND|INVALID_ARGUMENT|INTERNAL)\b",
        message,
    )
    model_match = re.search(r"Error calling model ['\"]([^'\"]+)['\"]", message)
    code = code_match.group(1) if code_match else type(error).__name__
    http_status = int(status_match.group(1)) if status_match else None

    if code == "API_KEY_INVALID":
        user_message = (
            "Google rejected the API key (API_KEY_INVALID). Check that the key is "
            "valid and enabled for the Gemini API."
        )
    elif code == "RESOURCE_EXHAUSTED":
        user_message = (
            "Google Gemini reported a quota or rate limit (RESOURCE_EXHAUSTED). "
            "Wait for the limit to reset or review the project's AI Studio limits."
        )
    elif code == "NOT_FOUND":
        user_message = (
            "Google could not find the requested Gemini model (NOT_FOUND). "
            "Check GEMINI_MODEL and the models enabled for this API key."
        )
    elif code == "PERMISSION_DENIED":
        user_message = (
            "Google denied access to the Gemini API request (PERMISSION_DENIED). "
            "Check API key restrictions and model access."
        )
    elif code == "UNAUTHENTICATED":
        user_message = (
            "Google did not authenticate the Gemini API request (UNAUTHENTICATED). "
            "Check the backend API key configuration."
        )
    else:
        user_message = f"Genie request failed ({code}). See technical details."

    return {
        "message": user_message,
        "diagnostics": {
            "exception": type(error).__name__,
            "provider_code": code,
            "http_status": http_status,
            "model": model_match.group(1) if model_match else None,
            "message": message or "No error message was provided.",
        },
    }


class DeliveryAddressContext(BaseModel):
    address_line: str = Field(..., min_length=1, max_length=500)
    city: str = Field(..., min_length=1, max_length=100)
    pincode: str = Field(..., min_length=1, max_length=6)
    country: str = Field(default="India", max_length=50)


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    mcp_token: str = Field(..., min_length=1, description="User's MCP bearer token")
    thread_id: str | None = Field(default=None, description="Optional existing thread ID")
    preferred_lang: Literal["auto", "en", "hi", "hinglish"] = Field(
        default="auto",
        description="Preferred reply language mode (auto, en, hi, or hinglish)",
    )
    delivery_address: DeliveryAddressContext | None = None
    selected_restaurant_id: str | None = Field(default=None, min_length=1, max_length=20)


def _validated_delivery_address(payload: ChatRequest) -> dict[str, str] | None:
    if payload.delivery_address is None:
        return None
    address = payload.delivery_address
    return normalize_delivery_address(
        address.address_line,
        address.city,
        address.pincode,
        address.country,
    )


def _validated_selected_restaurant(
    payload: ChatRequest,
    delivery_address: dict[str, str] | None,
    db: Session,
) -> dict[str, Any] | None:
    if payload.selected_restaurant_id is None:
        return None

    restaurant = db.get(Restaurant, payload.selected_restaurant_id)
    if restaurant is None:
        raise HTTPException(status_code=404, detail="Selected restaurant was not found.")
    if delivery_address and normalize_city(restaurant.city) != delivery_address["city"]:
        raise HTTPException(
            status_code=409,
            detail="The selected restaurant is not in your current delivery city.",
        )

    veg_types = sorted(
        {
            veg_type
            for (veg_type,) in db.query(Dish.veg_type)
            .filter(
                Dish.restaurant_id == restaurant.restaurant_id,
                Dish.is_available.is_(True),
            )
            .distinct()
            .all()
        }
    )
    return {
        "restaurant_id": restaurant.restaurant_id,
        "city": normalize_city(restaurant.city),
        "available_veg_types": veg_types,
        "vegetarian_only": bool(veg_types) and veg_types == ["veg"],
    }


def _agent_user_preferences(current_user: User) -> dict[str, Any]:
    return {
        "diet_preference": current_user.diet_preference,
        "allergens": list(current_user.allergens or []),
        "default_budget": float(current_user.default_budget or 2000),
    }


class ApprovalRequest(BaseModel):
    thread_id: str = Field(..., min_length=1)
    approved: bool
    mcp_token: str = Field(..., min_length=1, description="User's MCP bearer token")
    preview_token: str | None = Field(default=None, min_length=1)
    high_value_confirmed: bool = False


def format_sse(event_name: str, data: dict) -> str:
    """Format one Server-Sent Event block."""
    return f"event: {event_name}\ndata: {json.dumps(data)}\n\n"


def _resolve_thread_id(current_user: User, requested_id: str | None) -> str:
    """Ensure every chat thread belongs to the logged-in user."""
    prefix = f"user-{current_user.id}-"
    thread_id = requested_id or f"{prefix}{uuid4().hex[:8]}"
    if not thread_id.startswith(prefix):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this chat thread",
        )
    return thread_id


@router.post("")
async def chat(
    payload: ChatRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Send a message to the Twiggy Genie agent (non-streaming)."""
    thread_id = _resolve_thread_id(current_user, payload.thread_id)
    delivery_address = _validated_delivery_address(payload)
    selected_restaurant = _validated_selected_restaurant(
        payload, delivery_address, db
    )

    # Guardrail: refuse prompt-injection or off-topic requests immediately
    is_allowed, refusal = check_user_input(payload.message)
    if not is_allowed:
        return {
            "status": "completed",
            "thread_id": thread_id,
            "confirmation": None,
            "reply": refusal,
        }

    return await run_agent(
        user_message=payload.message,
        mcp_token=payload.mcp_token,
        thread_id=thread_id,
        preferred_lang=payload.preferred_lang,
        delivery_address=delivery_address,
        selected_restaurant=selected_restaurant,
        user_preferences=_agent_user_preferences(current_user),
    )


@router.post("/stream")
async def chat_stream(
    payload: ChatRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Stream the agent's reply, tool-call statuses, and HITL approval requests
    over Server-Sent Events (SSE).

    Frontend note: use fetch() streaming instead of EventSource so you can send
    the Authorization: Bearer <token> header.
    """
    thread_id = _resolve_thread_id(current_user, payload.thread_id)
    delivery_address = _validated_delivery_address(payload)
    selected_restaurant = _validated_selected_restaurant(
        payload, delivery_address, db
    )

    # Guardrail: check user input before starting Gemini
    is_allowed, refusal = check_user_input(payload.message)
    if not is_allowed:
        async def refusal_stream():
            yield format_sse("meta", {"thread_id": thread_id})
            yield format_sse("token", {"text": refusal})
            yield format_sse("done", {"thread_id": thread_id, "reply": refusal})

        return StreamingResponse(
            refusal_stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    async def event_generator():
        event_queue: asyncio.Queue[
            tuple[str, dict[str, Any] | Exception | None]
        ] = asyncio.Queue(maxsize=100)

        async def produce_events() -> None:
            try:
                async for item in stream_agent(
                    user_message=payload.message,
                    mcp_token=payload.mcp_token,
                    thread_id=thread_id,
                    preferred_lang=payload.preferred_lang,
                    delivery_address=delivery_address,
                    selected_restaurant=selected_restaurant,
                    user_preferences=_agent_user_preferences(current_user),
                ):
                    await event_queue.put(("event", item))
            except Exception as error:
                await event_queue.put(("error", error))
            finally:
                await event_queue.put(("finished", None))

        producer = asyncio.create_task(produce_events())
        try:
            while True:
                try:
                    kind, payload_item = await asyncio.wait_for(
                        event_queue.get(),
                        timeout=CHAT_STREAM_HEARTBEAT_SECONDS,
                    )
                except TimeoutError:
                    yield ": keep-alive\n\n"
                    continue

                if kind == "event":
                    if not isinstance(payload_item, dict):
                        raise RuntimeError("Chat stream produced an invalid event.")
                    item = payload_item
                    yield format_sse(item["event"], item["data"])
                elif kind == "error":
                    if not isinstance(payload_item, Exception):
                        raise RuntimeError("Chat stream produced an invalid error.")
                    error = payload_item
                    logger.error(
                        "Chat stream failed for thread %s",
                        thread_id,
                        exc_info=(type(error), error, error.__traceback__),
                    )
                    yield format_sse("error", _chat_error_details(error))
                    break
                else:
                    break
        finally:
            if not producer.done():
                producer.cancel()
            try:
                await producer
            except asyncio.CancelledError:
                pass

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/approve")
async def approve_action(
    payload: ApprovalRequest,
    current_user: User = Depends(get_current_user),
):
    """Approve or reject a paused place_order or cancel_order action."""
    prefix = f"user-{current_user.id}-"

    if not payload.thread_id.startswith(prefix):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this approval request",
        )

    return await resume_agent(
        thread_id=payload.thread_id,
        approved=payload.approved,
        mcp_token=payload.mcp_token,
        preview_token=payload.preview_token,
        high_value_confirmed=payload.high_value_confirmed,
    )
