import secrets
from datetime import datetime, timedelta, timezone

import jwt
from passlib.context import CryptContext

from app.config import settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    return pwd_context.verify(password, password_hash)


# Verifying against this hash when an email is unknown keeps login timing uniform.
_DUMMY_HASH = pwd_context.hash("timing-equaliser-not-a-real-password")


def verify_password_or_dummy(password: str, password_hash: str | None) -> bool:
    if password_hash is None:
        pwd_context.verify(password, _DUMMY_HASH)
        return False
    return verify_password(password, password_hash)


def create_access_token(user_id: str, token_version: int = 0) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=settings.access_token_minutes)
    return jwt.encode({"sub": user_id, "ver": token_version, "exp": expire}, settings.secret_key, algorithm="HS256")


def decode_token(token: str) -> tuple[str, int] | None:
    """Return (user_id, token_version) for a valid token, otherwise None."""
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=["HS256"], options={"require": ["sub", "exp"]})
    except jwt.InvalidTokenError:
        return None
    version = payload.get("ver", 0)
    return (payload["sub"], version) if isinstance(version, int) else None


def new_email_token() -> str:
    return secrets.token_urlsafe(32)
