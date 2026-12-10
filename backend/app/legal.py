"""Facts the Privacy Policy and Terms are built from.

The pages (frontend/src/pages/LegalPage.jsx) describe what this installation actually does: which outside
services receive data depends on the configuration, so those parts come from here, not from fixed text.
Bump TERMS_VERSION when either document changes in substance; every account is then asked to accept again.
Adding or changing an outside AI provider does that by itself (terms_version()): its name is in the documents.
"""
import hashlib

from app.config import settings
from app.services import llm, mail

TERMS_VERSION = "2026-12-10"


def terms_version() -> str:
    """The version accounts accept: TERMS_VERSION, plus a fingerprint of the outside AI providers this installation
    sends text to, so configuring a new one asks every account to accept again."""
    recipients = "|".join(llm.cloud_names()) + "#" + "|".join(llm.cloud_names_questions_only())
    if recipients == "#":
        return TERMS_VERSION
    return f"{TERMS_VERSION}.{hashlib.sha256(recipients.encode()).hexdigest()[:6]}"


def legal_facts() -> dict:
    cloud_ai = llm.cloud_names()
    return {
        "app_name": settings.app_name,
        "terms_version": terms_version(),
        "terms_date": TERMS_VERSION,
        "operator_name": settings.operator_name,
        "operator_address": settings.operator_address,
        "contact_email": settings.contact_email,
        "public_app_url": settings.public_app_url,
        "backup_retention_days": settings.backup_retention_days,
        "max_upload_mb": settings.max_upload_bytes // (1024 * 1024),
        "local_ai": bool(settings.ollama_url),
        "cloud_ai": cloud_ai,
        "cloud_ai_questions": llm.cloud_names_questions_only(),
        "web_search": bool(settings.tavily_api_key),
        "news_feeds": settings.news_feeds_enabled,
        "captcha": bool(settings.captcha_required and settings.turnstile_site_key),
        "email": mail.configured(),
    }
