"""Facts the Privacy Policy and Terms are built from.

The pages (frontend/src/pages/LegalPage.jsx) describe what this installation actually does: which outside
services receive data depends on the configuration, so those parts come from here, not from fixed text.
Bump TERMS_VERSION when either document changes in substance; every account is then asked to accept again.
"""
from app.config import settings
from app.services import mail

TERMS_VERSION = "2026-12-10"


def legal_facts() -> dict:
    cloud_ai = [name for name, key in (("Google Gemini", settings.gemini_api_key), ("OpenAI", settings.openai_api_key)) if key]
    return {
        "app_name": settings.app_name,
        "terms_version": TERMS_VERSION,
        "operator_name": settings.operator_name,
        "operator_address": settings.operator_address,
        "contact_email": settings.contact_email,
        "public_app_url": settings.public_app_url,
        "backup_retention_days": settings.backup_retention_days,
        "max_upload_mb": settings.max_upload_bytes // (1024 * 1024),
        "local_ai": bool(settings.ollama_url),
        "cloud_ai": cloud_ai,
        "web_search": bool(settings.tavily_api_key),
        "news_feeds": settings.news_feeds_enabled,
        "captcha": bool(settings.captcha_required and settings.turnstile_site_key),
        "email": mail.configured(),
    }
