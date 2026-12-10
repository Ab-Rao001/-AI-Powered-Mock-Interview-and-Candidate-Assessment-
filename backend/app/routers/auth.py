from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field
from starlette.requests import Request
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.deps import get_current_user
from app.legal import legal_facts, terms_version
from app.models import EmailToken, User
from app.security import create_access_token, hash_password, new_email_token, verify_password_or_dummy
from app.services.mail import send_email
from app.services.captcha import require_captcha

router = APIRouter(prefix="/api/auth", tags=["auth"])


class RegisterIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=150)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    captcha_token: str | None = Field(default=None, max_length=2048)
    accept_terms: bool = False


class LoginIn(BaseModel):
    email: EmailStr
    password: str
    captcha_token: str | None = Field(default=None, max_length=2048)


class TokenIn(BaseModel):
    token: str


class ForgotIn(BaseModel):
    email: EmailStr
    captcha_token: str | None = Field(default=None, max_length=2048)


class ResetIn(BaseModel):
    token: str
    password: str = Field(min_length=8, max_length=128)
    captcha_token: str | None = Field(default=None, max_length=2048)


def _issue(db: Session, user: User, purpose: str) -> str:
    token = new_email_token()
    db.add(
        EmailToken(
            user_id=user.id,
            token=token,
            purpose=purpose,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
        )
    )
    db.commit()
    return token


def _is_expired(expires_at: datetime, now: datetime | None = None) -> bool:
    """SQLite drops timezone metadata from DateTime columns; compare consistently."""
    current = now or datetime.now(timezone.utc)
    expiry = expires_at if expires_at.tzinfo else expires_at.replace(tzinfo=timezone.utc)
    return expiry < current


def _public_user(user: User) -> dict:
    return {
        "id": user.id,
        "full_name": user.full_name,
        "email": user.email,
        "email_verified": user.email_verified,
        "is_admin": user.is_admin,
        "terms_accepted": user.terms_version == terms_version(),
        "education": user.education,
        "field_of_study": user.field_of_study,
        "experience_level": user.experience_level,
        "preferred_category": user.preferred_category,
        "target_role_id": user.target_role_id,
        "consent_audio": user.consent_audio,
        "consent_video": user.consent_video,
        "consent_profile_analysis": user.consent_profile_analysis,
        "theme": user.theme,
        "notify_email": user.notify_email,
        "practice_reminders": user.practice_reminders,
        "professional_summary": user.professional_summary,
        "profile_links": user.profile_links,
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }


@router.get("/legal")
def legal():
    """Public: what the Privacy Policy and Terms need to describe this installation (operator, services used)."""
    return legal_facts()


@router.post("/accept-terms")
def accept_terms(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Record that the signed-in account accepted the current Terms and Privacy Policy."""
    user.terms_version = terms_version()
    user.terms_accepted_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(user)
    return _public_user(user)


@router.get("/security-config")
def security_config():
    return {"captcha_required": settings.captcha_required, "site_key": settings.turnstile_site_key if settings.captcha_required else ""}


@router.post("/register")
def register(body: RegisterIn, request: Request, db: Session = Depends(get_db)):
    require_captcha(body.captcha_token, request.client.host if request.client else None)
    if not body.accept_terms:
        raise HTTPException(400, "Accept the Terms and Privacy Policy to create an account")
    email = body.email.lower()
    generic = {"message": "Account created. Verify your email before signing in.", "email_sent": False}
    existing = db.query(User).filter(User.email == email).first()
    if existing:
        # Same response as a new sign-up so the endpoint cannot be used to discover registered emails.
        # The real owner is told by email instead.
        try:
            generic["email_sent"] = send_email(
                existing.email,
                "InterviewAI sign-up attempt",
                "Someone tried to create an InterviewAI account with this email. "
                f"If it was you, sign in or reset your password at {settings.public_app_url}.",
            )
        except Exception:
            generic["email_sent"] = False
        return generic
    user = User(full_name=body.full_name.strip(), email=email, password_hash=hash_password(body.password),
                terms_version=terms_version(), terms_accepted_at=datetime.now(timezone.utc))
    db.add(user)
    db.commit()
    db.refresh(user)
    token = _issue(db, user, "verify")
    link = f"{settings.public_app_url}/verify?token={token}"
    sent = False
    try:
        sent = send_email(user.email, "Verify your InterviewAI email", f"Open this link to verify your email:\n{link}")
    except Exception:
        sent = False
    payload = {**generic, "email_sent": sent}
    if not sent and settings.expose_dev_tokens:
        payload["verification_token"] = token
        payload["verification_url"] = link
    return payload


@router.post("/verify-email")
def verify_email(body: TokenIn, db: Session = Depends(get_db)):
    row = db.query(EmailToken).filter(EmailToken.token == body.token, EmailToken.purpose == "verify").first()
    if not row or row.used or _is_expired(row.expires_at):
        raise HTTPException(400, "This verification link is invalid or expired")
    user = db.get(User, row.user_id)
    if not user:
        raise HTTPException(400, "Account not found")
    user.email_verified = True
    row.used = True
    db.commit()
    return {"message": "Email verified. You can sign in.", "access_token": create_access_token(user.id, user.token_version), "user": _public_user(user)}


@router.post("/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    require_captcha(body.captcha_token, request.client.host if request.client else None)
    user = db.query(User).filter(User.email == body.email.lower()).first()
    now = datetime.now(timezone.utc)
    if user and user.locked_until:
        locked = user.locked_until if user.locked_until.tzinfo else user.locked_until.replace(tzinfo=timezone.utc)
        if locked > now:
            raise HTTPException(429, "Too many failed attempts. Try again later.")
    if not verify_password_or_dummy(body.password, user.password_hash if user else None):
        if user:
            user.failed_attempts += 1
            if user.failed_attempts >= settings.login_max_attempts:
                user.locked_until = now + timedelta(minutes=settings.login_lock_minutes)
                user.failed_attempts = 0
            db.commit()
        raise HTTPException(401, "Email or password is incorrect")
    if not user.email_verified:
        raise HTTPException(403, "Verify your email before signing in")
    if user.disabled:
        raise HTTPException(403, "This account has been disabled. Contact support.")
    user.failed_attempts = 0
    user.locked_until = None
    db.commit()
    return {"access_token": create_access_token(user.id, user.token_version), "token_type": "bearer", "user": _public_user(user)}


@router.post("/forgot-password")
def forgot(body: ForgotIn, request: Request, db: Session = Depends(get_db)):
    require_captcha(body.captcha_token, request.client.host if request.client else None)
    user = db.query(User).filter(User.email == body.email.lower()).first()
    response = {"message": "If that email is registered, a reset link is ready."}
    if not user:
        return response
    token = _issue(db, user, "reset")
    link = f"{settings.public_app_url}/reset?token={token}"
    sent = False
    try:
        sent = send_email(user.email, "Reset your InterviewAI password", f"Reset your password:\n{link}")
    except Exception:
        sent = False
    if not sent and settings.expose_dev_tokens:
        response["reset_token"] = token
        response["reset_url"] = link
    return response


@router.post("/reset-password")
def reset(body: ResetIn, request: Request, db: Session = Depends(get_db)):
    require_captcha(body.captcha_token, request.client.host if request.client else None)
    row = db.query(EmailToken).filter(EmailToken.token == body.token, EmailToken.purpose == "reset").first()
    if not row or row.used or _is_expired(row.expires_at):
        raise HTTPException(400, "This reset link is invalid or expired")
    user = db.get(User, row.user_id)
    if not user:
        raise HTTPException(400, "Account not found")
    user.password_hash = hash_password(body.password)
    user.email_verified = True
    user.token_version = (user.token_version or 0) + 1
    user.failed_attempts = 0
    user.locked_until = None
    row.used = True
    db.commit()
    return {"message": "Password updated. You can sign in."}


@router.get("/me")
def me(user: User = Depends(get_current_user)):
    return _public_user(user)
