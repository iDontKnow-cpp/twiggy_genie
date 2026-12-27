import json
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.agent import resume_agent, run_agent, stream_agent
from app.auth import get_current_user
from app.guardrails import check_user_input
from app.models import User

router = APIRouter(prefix="/api/chat", tags=["Chat"])


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    mcp_token: str = Field(..., min_length=1, description="User's MCP bearer token")
    thread_id: str | None = Field(default=None, description="Optional existing thread ID")
    preferred_lang: Literal["auto", "en", "hi", "hinglish"] = Field(
        default="auto",
        description="Preferred reply language mode (auto, en, hi, or hinglish)",
    )


class ApprovalRequest(BaseModel):
    thread_id: str = Field(..., min_length=1)
    approved: bool
    mcp_token: str = Field(..., min_length=1, description="User's MCP bearer token")
    preview_token: str | None = Field(default=None, min_length=1)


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
):
    """Send a message to the Twiggy Genie agent (non-streaming)."""
    thread_id = _resolve_thread_id(current_user, payload.thread_id)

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
    )


@router.post("/stream")
async def chat_stream(
    payload: ChatRequest,
    current_user: User = Depends(get_current_user),
):
    """
    Stream the agent's reply, tool-call statuses, and HITL approval requests
    over Server-Sent Events (SSE).

    Frontend note: use fetch() streaming instead of EventSource so you can send
    the Authorization: Bearer <token> header.
    """
    thread_id = _resolve_thread_id(current_user, payload.thread_id)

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
        try:
            async for item in stream_agent(
                user_message=payload.message,
                mcp_token=payload.mcp_token,
                thread_id=thread_id,
                preferred_lang=payload.preferred_lang,
            ):
                yield format_sse(item["event"], item["data"])
        except Exception as error:
            yield format_sse("error", {"message": str(error)})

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
    )
