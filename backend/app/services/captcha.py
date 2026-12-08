from urllib.parse import urlparse

import httpx
from fastapi import HTTPException

from app.config import settings


def require_captcha(token: str | None, remote_ip: str | None = None) -> None:
    if not settings.captcha_required:
        return
    if not token:
        raise HTTPException(400, "Complete the security check and try again")
    try:
        response = httpx.post(
            "https://challenges.cloudflare.com/turnstile/v0/siteverify",
            data={"secret": settings.turnstile_secret_key, "response": token, "remoteip": remote_ip},
            timeout=5.0,
        )
        response.raise_for_status()
        result = response.json()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(503, "The security check is temporarily unavailable") from None
    expected_host = urlparse(settings.public_app_url).hostname
    if not result.get("success") or (
        settings.app_env.lower() in {"production", "prod"}
        and expected_host
        and expected_host != result.get("hostname")
    ):
        raise HTTPException(400, "The security check could not be verified. Try again")
