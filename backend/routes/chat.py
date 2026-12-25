from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.agent import resume_agent, run_agent
from app.auth import get_current_user
from app.models import User

router = APIRouter(prefix="/api/chat", tags=["Chat"])


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    mcp_token: str = Field(..., min_length=1, description="User's MCP bearer token")
    thread_id: str | None = Field(default=None, description="Optional existing thread ID")


class ApprovalRequest(BaseModel):
    thread_id: str = Field(..., min_length=1)
    approved: bool
    mcp_token: str = Field(..., min_length=1, description="User's MCP bearer token")


@router.post("")
async def chat(
    payload: ChatRequest,
    current_user: User = Depends(get_current_user),
):
    """Send a message to the Twiggy Genie agent."""
    prefix = f"user-{current_user.id}-"
    thread_id = payload.thread_id or f"{prefix}{uuid4().hex[:8]}"

    # Ownership check: a user can only use their own thread IDs
    if not thread_id.startswith(prefix):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this chat thread",
        )

    return await run_agent(
        user_message=payload.message,
        mcp_token=payload.mcp_token,
        thread_id=thread_id,
    )


@router.post("/approve")
async def approve_action(
    payload: ApprovalRequest,
    current_user: User = Depends(get_current_user),
):
    """Approve or reject a paused place_order or cancel_order action."""
    prefix = f"user-{current_user.id}-"

    # Ownership check: prevent approving/rejecting another user's checkpoint
    if not payload.thread_id.startswith(prefix):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this approval request",
        )

    return await resume_agent(
        thread_id=payload.thread_id,
        approved=payload.approved,
        mcp_token=payload.mcp_token,
    )
