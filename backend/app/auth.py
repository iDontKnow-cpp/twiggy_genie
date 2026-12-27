import hashlib
import hmac
import secrets

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AuthToken, User
from app.schemas import UserOut

bearer_scheme = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    """Hash a password with a random salt using PBKDF2-SHA256."""
    salt = secrets.token_hex(16)
    password_bytes = password.encode("utf-8")
    salt_bytes = salt.encode("utf-8")
    derived = hashlib.pbkdf2_hmac("sha256", password_bytes, salt_bytes, 100_000)
    return f"{salt}:{derived.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Check if a plain password matches the saved salt:hash string."""
    if ":" not in stored_hash:
        return False
    salt, expected_hex = stored_hash.split(":", 1)
    derived = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000
    )
    return hmac.compare_digest(derived.hex(), expected_hex)


def generate_token() -> str:
    """Create a random URL-safe bearer token."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """Return the SHA-256 hex hash of a bearer token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def user_to_out(user: User) -> UserOut:
    """Convert a User database model to the safe UserOut schema."""
    return UserOut(
        id=user.id,
        name=user.name,
        email=user.email,
        address=user.default_address,
        has_mcp_token=user.mcp_token_hash is not None,
        mcp_token_created_at=user.mcp_token_created_at,
        created_at=user.created_at,
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Find the logged-in user from the Authorization: Bearer <token> header."""
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing bearer token",
        )

    token_hash = hash_token(credentials.credentials)
    token_row = db.query(AuthToken).filter(AuthToken.token_hash == token_hash).first()
    if not token_row:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        )

    user = db.query(User).filter(User.id == token_row.user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
        )
    return user


def get_mcp_user(raw_token: str, db: Session) -> User | None:
    """Look up a user by the SHA-256 hash of their per-user MCP bearer token."""
    if not raw_token:
        return None
    token_hash = hash_token(raw_token)
    return db.query(User).filter(User.mcp_token_hash == token_hash).first()
