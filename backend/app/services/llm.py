"""Thin JSON-mode client for the language models.

Providers, in order of preference:

1. **Ollama** (local, no data leaves the server): each task is routed to the model the
   project assigned it, e.g. Qwen3 for CV analysis and question generation, Gemma 3 for
   topic extraction and report summaries. Fine-tuned models are used by changing the model
   names in the settings (``OLLAMA_MAIN_MODEL`` / ``OLLAMA_LIGHT_MODEL``).
2. **Cloud models** whose keys are set, in ``CLOUD_ORDER`` (default Groq, Gemini, OpenRouter, then any
   OpenAI-compatible API): when the local model is down, fails, or (``CLOUD_WHEN_LOCAL_BUSY``) is already working.
   A provider that refuses or times out is rested for a while and the next one is tried. A free Gemini key never
   receives personal text (CVs, uploads, answers): Google may use free-tier data to improve its products.

Every caller must handle ``None``: it means no provider is available or the call failed,
and the caller falls back to the trained models or rule-based behaviour.
"""
import json
import logging
import re
import threading
import time
from urllib.parse import urlparse

import httpx

from app.config import settings

logger = logging.getLogger("interviewai.llm")

# Task -> which local model handles it ("main" = Qwen3, "light" = Gemma 3).
TASKS = {
    "cv_analysis": "main",
    "topics": "light",
    "questions": "main",
    "government_questions": "main",
    "follow_up": "main",
    "evaluation": "main",
    "feedback": "main",
    "research": "main",
    "summary": "light",
}

# Output budget per task (tokens). A reply that hits it is cut off and treated as a failure, so a
# model that loops costs seconds of CPU time, not minutes. Generous for normal answers.
TASK_TOKENS = {"summary": 350, "follow_up": 200, "feedback": 450, "evaluation": 550, "topics": 700, "research": 900,
               "questions": 1400, "government_questions": 1400, "cv_analysis": 1400}

_status_lock = threading.Lock()
_ollama_checked_at = 0.0
_ollama_models: set[str] = set()
_used: dict[str, str] = {}  # task -> model that answered last (for method labels)
_local_running = 0  # requests the local model is working on now (background scoring, question writing, ...)
_local_lock = threading.Lock()

# Hosts of OpenAI-compatible APIs, named as users know them (Privacy Policy, settings page, live progress).
CLOUD_NAMES = {
    "api.openai.com": "OpenAI", "api.groq.com": "Groq", "openrouter.ai": "OpenRouter", "api.mistral.ai": "Mistral AI",
    "api.cerebras.ai": "Cerebras", "integrate.api.nvidia.com": "NVIDIA NIM", "models.github.ai": "GitHub Models",
    "ollama.com": "Ollama Cloud", "api.together.xyz": "Together AI", "api.deepseek.com": "DeepSeek",
    "api.x.ai": "xAI", "generativelanguage.googleapis.com": "Google Gemini",
}
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
# Tasks whose prompts carry the candidate's own text (CV, uploads, answers). Question writing passes it explicitly.
PERSONAL_TASKS = {"cv_analysis", "evaluation", "feedback", "follow_up", "summary", "topics"}
# Seconds a cloud provider is skipped after refusing (429: limit reached) or failing, so others are tried first.
REST_SECONDS = {429: 120}
DEFAULT_REST_SECONDS = 30
_resting: dict[str, float] = {}


def openai_compatible_name(short: bool = False) -> str:
    """Who receives requests sent to OPENAI_BASE_URL."""
    host = (urlparse(settings.openai_base_url).hostname or "").lower()
    if host in LOCAL_HOSTS:
        return "AI gateway" if short else "an AI gateway on our server and the AI providers it forwards requests to"
    return CLOUD_NAMES.get(host, host)


def _cloud(provider: str) -> dict:
    """Key, model, address and display name of a cloud provider."""
    return {
        "groq": {"key": settings.groq_api_key, "model": settings.groq_model, "url": "https://api.groq.com/openai/v1",
                 "name": "Groq", "short": "Groq"},
        "openrouter": {"key": settings.openrouter_api_key, "model": settings.openrouter_model,
                       "url": "https://openrouter.ai/api/v1", "name": "OpenRouter", "short": "OpenRouter",
                       # Only providers that do not store the text or train on it (OpenRouter's data policy filter).
                       "extra": {"provider": {"data_collection": "deny"}}},
        "gemini": {"key": settings.gemini_api_key, "model": settings.gemini_model, "name": "Google Gemini", "short": "Gemini"},
        "openai": {"key": settings.openai_api_key, "model": settings.openai_model, "url": settings.openai_base_url,
                   "name": openai_compatible_name(), "short": openai_compatible_name(short=True)},
    }[provider]


def _personal(task: str, personal: bool | None) -> bool:
    return task in PERSONAL_TASKS if personal is None else personal


def cloud_providers(personal: bool = True, include_resting: bool = True) -> list[str]:
    """Configured cloud providers in CLOUD_ORDER that may receive this request."""
    now = time.monotonic()
    return [p for p in settings.cloud_order_list
            if _cloud(p)["key"]
            and not (p == "gemini" and settings.gemini_free_tier and personal)
            and (include_resting or _resting.get(p, 0) <= now)]


def cloud_names() -> list[str]:
    """Cloud AI providers that may receive the candidate's own text, for the Privacy Policy."""
    return list(dict.fromkeys(_cloud(p)["name"] for p in cloud_providers(personal=True)))


def cloud_names_questions_only() -> list[str]:
    """Providers that only write questions from role descriptions, research and news (a free Gemini key)."""
    return [_cloud(p)["name"] for p in cloud_providers(personal=False) if p not in cloud_providers(personal=True)]


def cloud_provider() -> str | None:
    """The first cloud provider for requests without personal text."""
    providers = cloud_providers(personal=False)
    return providers[0] if providers else None


def cloud_label() -> str | None:
    """'Groq · openai/gpt-oss-120b, then OpenRouter · openrouter/free', for the settings page."""
    labels = []
    for p in cloud_providers(personal=False):
        only = "" if p in cloud_providers(personal=True) else " (question writing only)"
        labels.append(f"{_cloud(p)['name']} · {_cloud(p)['model']}{only}")
    return ", then ".join(labels) or None


def _local_full() -> bool:
    return _local_running >= max(1, settings.ollama_parallel)


def _rest(provider: str, status: int | None) -> None:
    _resting[provider] = time.monotonic() + REST_SECONDS.get(status, DEFAULT_REST_SECONDS)


def ollama_model(task: str) -> str:
    return settings.ollama_light_model if TASKS.get(task) == "light" else settings.ollama_main_model


def _ollama_ready(model: str) -> bool:
    """Whether Ollama is reachable and has ``model``; cached for 30 s so a stopped server costs nothing."""
    global _ollama_checked_at, _ollama_models
    if not settings.ollama_url:
        return False
    with _status_lock:
        if time.monotonic() - _ollama_checked_at > 30:
            try:
                tags = httpx.get(f"{settings.ollama_url}/api/tags", timeout=2).json()
                _ollama_models = {m["name"] for m in tags.get("models", [])}
                _ollama_models |= {name.removesuffix(":latest") for name in _ollama_models}
            except (httpx.HTTPError, ValueError, KeyError):
                _ollama_models = set()
            _ollama_checked_at = time.monotonic()
        return model in _ollama_models


def local_status() -> dict:
    """Which local models Ollama serves, and whether the configured ones are installed (cached 30 s)."""
    models = []
    for role, name, tasks in (("main", settings.ollama_main_model, [t for t, r in TASKS.items() if r == "main"]),
                              ("light", settings.ollama_light_model, [t for t, r in TASKS.items() if r == "light"])):
        models.append({"role": role, "name": name, "installed": _ollama_ready(name), "tasks": tasks,
                       "fine_tuned": name.startswith("interviewai")})
    return {"configured": bool(settings.ollama_url), "running": bool(_ollama_models), "models": models}


def llm_available(task: str = "questions", personal: bool | None = None) -> bool:
    return _ollama_ready(ollama_model(task)) or bool(cloud_providers(_personal(task, personal)))


def local_busy(task: str) -> bool:
    """True when ``task`` would go to the local model and it is already running as many requests as it serves at
    once: a new request would wait in line, up to a minute on a CPU. Calls the candidate is waiting for check this
    and use their non-AI wording instead of waiting."""
    provider = provider_for(task)
    return bool(provider and provider.startswith("ollama:")) and _local_full()


def provider_for(task: str, personal: bool | None = None) -> str | None:
    """The provider a request would go to first: 'ollama:<model>', 'groq', 'openrouter', 'gemini', 'openai' or None."""
    chain = _chain(task, personal)
    return chain[0] if chain else None


def _chain(task: str, personal: bool | None = None) -> list[str]:
    """Providers to try in turn. The local model first (no data leaves the server); the cloud before it only when
    the local model is busy and CLOUD_WHEN_LOCAL_BUSY is on; cloud providers that are resting are skipped."""
    clouds = cloud_providers(_personal(task, personal), include_resting=False)
    if not _ollama_ready(ollama_model(task)):
        return clouds
    local = f"ollama:{ollama_model(task)}"
    if clouds and settings.cloud_when_local_busy and _local_full():
        return clouds + [local]
    return [local] + clouds


def last_model(task: str) -> str:
    return _used.get(task, "")


def model_label(provider: str | None) -> str:
    """A readable name for a provider_for() value, shown in live progress."""
    if not provider:
        return ""
    if provider.startswith("ollama:"):
        name = provider.split(":", 1)[1]
        if name.startswith("interviewai"):
            return "Qwen3-4B fine-tuned for InterviewAI (local)"
        known = {"qwen3:4b": "Qwen3-4B", "gemma3:4b": "Gemma 3 4B"}
        return f"{known.get(name, name)} (local)"
    if provider in {"groq", "openrouter", "gemini", "openai"}:
        return f"{_cloud(provider)['short']} (cloud)"
    return provider


def complete_json(system: str, user: str, task: str = "questions", schema: dict | None = None,
                  personal: bool | None = None) -> dict | None:
    """``schema`` (JSON Schema) constrains local models to exactly that structure. ``personal``: the prompt carries
    the candidate's own text (CV, uploads, answers); by default decided by the task."""
    chain = _chain(task, personal)
    if not chain:
        return None
    from app.services import progress

    for provider in chain:
        progress.note_model(model_label(provider))
        try:
            result = _call(provider, task, system, user, schema)
        except httpx.HTTPStatusError as exc:
            # Never log the request: it may contain CV text or answers.
            logger.warning("LLM request to %s failed with HTTP %s", provider, exc.response.status_code)
            if not provider.startswith("ollama:"):
                _rest(provider, exc.response.status_code)
            continue
        except httpx.HTTPError as exc:
            logger.warning("LLM request to %s failed: %s", provider, type(exc).__name__)
            if not provider.startswith("ollama:"):
                _rest(provider, None)
            continue
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            logger.warning("LLM reply from %s was unusable: %s", provider, type(exc).__name__)
            continue
        if not isinstance(result, dict):
            logger.warning("LLM response from %s was not a JSON object", provider)
            continue
        _used[task] = provider
        return result
    return None


def _call(provider: str, task: str, system: str, user: str, schema: dict | None) -> dict:
    if provider.startswith("ollama:"):
        global _local_running
        with _local_lock:
            _local_running += 1
        try:
            return _ollama(provider.split(":", 1)[1], system, user, schema, TASK_TOKENS.get(task, 1200))
        finally:
            with _local_lock:
                _local_running -= 1
    if provider == "gemini":
        return _gemini(system, user)
    cloud = _cloud(provider)
    return _chat(cloud["url"], cloud["key"], cloud["model"], system, user, cloud.get("extra"))


def _parse_json(text: str) -> dict:
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json").strip()
    try:
        return json.loads(text)
    except ValueError:
        start, end = text.find("{"), text.rfind("}")  # JSON wrapped in prose
        if start == -1 or end <= start:
            raise
        return json.loads(text[start : end + 1])


def _sampling(model: str) -> dict:
    if model.startswith("qwen3") or "qwen" in model:
        # Qwen's recommended non-thinking settings; low temperatures make it loop in JSON mode.
        return {"temperature": 0.7, "top_p": 0.8, "top_k": 20, "repeat_penalty": 1.05}
    # Gemma 3's recommended settings; lower temperatures made it repeat itself inside JSON strings.
    return {"temperature": 1.0, "top_p": 0.95, "top_k": 64}


def _ollama(model: str, system: str, user: str, schema: dict | None = None, max_tokens: int = 1200) -> dict:
    try:
        return _ollama_call(model, system, user, True, schema, max_tokens)
    except httpx.HTTPStatusError as exc:
        # JSON-constrained decoding can loop on whitespace and be aborted ("token repeat limit");
        # one unconstrained retry, parsed from the plain reply, usually succeeds.
        if exc.response.status_code != 500:
            raise
        logger.info("Retrying %s without JSON-constrained decoding", model)
        return _ollama_call(model, system + " Reply with the JSON object only.", user, False, None, max_tokens)


def _ollama_call(model: str, system: str, user: str, constrained: bool, schema: dict | None, max_tokens: int) -> dict:
    response = httpx.post(
        f"{settings.ollama_url}/api/chat",
        json={
            "model": model,
            "stream": False,
            **({"format": schema or "json"} if constrained else {}),
            "think": False,  # Qwen3: answer directly, no reasoning trace (much faster on CPU)
            "keep_alive": "30m",
            "options": {**_sampling(model), "num_ctx": settings.ollama_context, "num_predict": max_tokens,
                        **({"num_thread": settings.ollama_threads} if settings.ollama_threads else {})},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        },
        timeout=settings.ollama_timeout_seconds,
    )
    response.raise_for_status()
    body = response.json()
    if body.get("done_reason") == "length":
        raise ValueError(f"reply cut off at {max_tokens} tokens")  # incomplete JSON; never repaired into a guess
    return _parse_json(body["message"]["content"])


def _post(url: str, headers: dict, body: dict) -> httpx.Response:
    """POST with a deadline for the whole reply (LLM_TIMEOUT_SECONDS). Some gateways send keep-alive spaces while a
    slow model thinks, so a timeout per read alone would let a candidate wait for minutes."""
    deadline = time.monotonic() + settings.llm_timeout_seconds
    with httpx.stream("POST", url, headers=headers, json=body, timeout=settings.llm_timeout_seconds) as response:
        content = b""
        for chunk in response.iter_bytes():
            content += chunk
            if time.monotonic() > deadline:
                raise httpx.ReadTimeout("no complete reply within LLM_TIMEOUT_SECONDS", request=response.request)
        return httpx.Response(response.status_code, content=content, request=response.request,
                              headers={"content-type": response.headers.get("content-type", "application/json")})


def _chat(base_url: str, key: str, model: str, system: str, user: str, extra: dict | None = None) -> dict:
    """An OpenAI-compatible chat completions API (Groq, OpenRouter, OpenAI, ...)."""
    url = base_url.rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {key}"}
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    response = _post(url, headers, {"model": model, "temperature": 0.3, "response_format": {"type": "json_object"},
                                    "messages": messages, **(extra or {})})
    if response.status_code in (400, 422):
        # Reasoning models refuse a temperature and some providers or models refuse JSON mode: ask plainly instead.
        messages[0] = {"role": "system", "content": system + " Reply with the JSON object only."}
        response = _post(url, headers, {"model": model, "messages": messages, **(extra or {})})
    response.raise_for_status()
    return _parse_json(response.json()["choices"][0]["message"]["content"] or "")


def gemini_models() -> list[str]:
    return [m.strip() for m in settings.gemini_model.split(",") if m.strip()]


def _gemini(system: str, user: str) -> dict:
    """GEMINI_MODEL may list backups: a model that is retired (404), over its limit (429) or overloaded (503,
    "high demand") hands the request to the next one."""
    models = gemini_models()
    for index, model in enumerate(models):
        # The key travels in a header, not the URL, so it cannot leak into proxy or error logs.
        response = _post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            {"x-goog-api-key": settings.gemini_api_key},
            {
                "system_instruction": {"parts": [{"text": system}]},
                "contents": [{"parts": [{"text": user}]}],
                "generationConfig": {"temperature": 0.3, "responseMimeType": "application/json"},
            },
        )
        if response.status_code in (404, 429, 503) and index < len(models) - 1:
            logger.info("Gemini model %s answered HTTP %s; trying %s", model, response.status_code, models[index + 1])
            continue
        response.raise_for_status()
        return _parse_json(response.json()["candidates"][0]["content"]["parts"][0]["text"])
    raise ValueError("GEMINI_MODEL lists no model")
