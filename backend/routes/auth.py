from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.auth import (
    bearer_scheme,
    ensure_mcp_token,
    generate_token,
    get_current_user,
    hash_password,
    hash_token,
    user_to_out,
    verify_password,
)
from app.database import get_db
from app.models import AuthToken, User
from app.schemas import AuthOut, LoginIn, McpTokenOut, RegisterIn, UserOut

router = APIRouter(prefix="/api/auth", tags=["Auth"])


@router.post("/register", response_model=AuthOut, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterIn, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    existing = db.query(User).filter(User.email == email).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email is already registered",
        )

    user = User(
        name=payload.name.strip(),
        email=email,
        password_hash=hash_password(payload.password),
        default_address=None,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    mcp_token, _ = ensure_mcp_token(user, db)

    raw_token = generate_token()
    db.add(AuthToken(user_id=user.id, token_hash=hash_token(raw_token)))
    db.commit()

    return AuthOut(access_token=raw_token, mcp_token=mcp_token, user=user_to_out(user))


@router.post("/login", response_model=AuthOut)
def login(payload: LoginIn, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    user = db.query(User).filter(User.email == email).first()
    if (
        not user
        or user.password_hash is None
        or not verify_password(payload.password, user.password_hash)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    raw_token = generate_token()
    mcp_token, _ = ensure_mcp_token(user, db)
    db.add(AuthToken(user_id=user.id, token_hash=hash_token(raw_token)))
    db.commit()

    return AuthOut(access_token=raw_token, mcp_token=mcp_token, user=user_to_out(user))


@router.post("/logout")
def logout(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
):
    if credentials and credentials.scheme.lower() == "bearer":
        token_hash = hash_token(credentials.credentials)
        token_row = db.query(AuthToken).filter(AuthToken.token_hash == token_hash).first()
        if token_row:
            db.delete(token_row)
            db.commit()
    return {"message": "Logged out"}


@router.get("/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)):
    return user_to_out(current_user)


@router.get("/mcp-token", response_model=McpTokenOut)
def get_mcp_token(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return the account's automatically provisioned MCP bearer token."""
    token, created_at = ensure_mcp_token(current_user, db)
    return McpTokenOut(token=token, created_at=created_at)


@router.delete("/mcp-token")
def revoke_mcp_token(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Revoke the user's MCP bearer token so it can no longer access /mcp."""
    current_user.mcp_token_hash = None
    current_user.mcp_token_created_at = None
    db.commit()
    return {"message": "MCP token revoked"}
