import json

import httpx

from app.config import settings


def llm_available() -> bool:
    return bool(settings.gemini_api_key or settings.openai_api_key)


def complete_json(system: str, user: str) -> dict | None:
    try:
        if settings.gemini_api_key:
            return _gemini(system, user)
        if settings.openai_api_key:
            return _openai(system, user)
    except Exception:
        return None
    return None


def _openai(system: str, user: str) -> dict | None:
    response = httpx.post(
        "https://api.openai.com/v1/chat/completions",
        headers={"Authorization": f"Bearer {settings.openai_api_key}"},
        json={
            "model": settings.openai_model,
            "temperature": 0.4,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        },
        timeout=40,
    )
    response.raise_for_status()
    content = response.json()["choices"][0]["message"]["content"]
    return json.loads(content)


def _gemini(system: str, user: str) -> dict | None:
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/{settings.gemini_model}:generateContent"
        f"?key={settings.gemini_api_key}"
    )
    response = httpx.post(
        url,
        json={
            "system_instruction": {"parts": [{"text": system}]},
            "contents": [{"parts": [{"text": user}]}],
            "generationConfig": {"temperature": 0.4, "responseMimeType": "application/json"},
        },
        timeout=40,
    )
    response.raise_for_status()
    text = response.json()["candidates"][0]["content"]["parts"][0]["text"]
    return json.loads(text)
