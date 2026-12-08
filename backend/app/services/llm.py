"""Thin JSON-mode client for the configured LLM provider (Gemini first, then OpenAI).

Every caller must handle ``None``: it means no provider is configured or the call failed,
and the caller falls back to its rule-based behaviour.
"""
import json
import logging

import httpx

from app.config import settings

logger = logging.getLogger("interviewai.llm")


def llm_available() -> bool:
    return bool(settings.gemini_api_key or settings.openai_api_key)


def complete_json(system: str, user: str) -> dict | None:
    provider = "gemini" if settings.gemini_api_key else "openai" if settings.openai_api_key else None
    if provider is None:
        return None
    try:
        result = _gemini(system, user) if provider == "gemini" else _openai(system, user)
    except httpx.HTTPStatusError as exc:
        # Never log the request: it may contain CV text or answers.
        logger.warning("LLM request to %s failed with HTTP %s", provider, exc.response.status_code)
        return None
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
        logger.warning("LLM request to %s failed: %s", provider, type(exc).__name__)
        return None
    if not isinstance(result, dict):
        logger.warning("LLM response from %s was not a JSON object", provider)
        return None
    return result


def _openai(system: str, user: str) -> dict:
    response = httpx.post(
        "https://api.openai.com/v1/chat/completions",
        headers={"Authorization": f"Bearer {settings.openai_api_key}"},
        json={
            "model": settings.openai_model,
            "temperature": 0.3,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        },
        timeout=settings.llm_timeout_seconds,
    )
    response.raise_for_status()
    return json.loads(response.json()["choices"][0]["message"]["content"])


def _gemini(system: str, user: str) -> dict:
    # The key travels in a header, not the URL, so it cannot leak into proxy or error logs.
    response = httpx.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{settings.gemini_model}:generateContent",
        headers={"x-goog-api-key": settings.gemini_api_key},
        json={
            "system_instruction": {"parts": [{"text": system}]},
            "contents": [{"parts": [{"text": user}]}],
            "generationConfig": {"temperature": 0.3, "responseMimeType": "application/json"},
        },
        timeout=settings.llm_timeout_seconds,
    )
    response.raise_for_status()
    return json.loads(response.json()["candidates"][0]["content"]["parts"][0]["text"])
