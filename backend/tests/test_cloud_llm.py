"""Cloud language models: any OpenAI-compatible provider (OPENAI_BASE_URL), the plain retry for models that refuse
JSON mode or a temperature, using the cloud while the local model is busy, and naming the provider to users."""
import httpx
import pytest

from app.config import Settings, settings
from app.legal import legal_facts
from app.services import llm


class FakeCloud:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def post(self, url, headers=None, json=None, **_):
        self.calls.append({"url": url, "headers": headers, "json": json})
        status, content = self.replies.pop(0)
        body = {"choices": [{"message": {"content": content}}]} if status == 200 else {"error": {"message": "unsupported"}}
        return httpx.Response(status, json=body, request=httpx.Request("POST", url))


@pytest.fixture
def groq(monkeypatch):
    monkeypatch.setattr(settings, "ollama_url", "")
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(settings, "openai_api_key", "test-key")
    monkeypatch.setattr(settings, "openai_base_url", "https://api.groq.com/openai/v1/")
    monkeypatch.setattr(settings, "openai_model", "openai/gpt-oss-120b")

    def install(*replies):
        fake = FakeCloud(*replies)
        monkeypatch.setattr(llm.httpx, "post", fake.post)
        return fake
    return install


def test_any_openai_compatible_provider_is_used_and_named(groq):
    fake = groq((200, '<think>plan</think>\n```json\n{"questions": []}\n```'))
    assert llm.complete_json("system", "user", task="questions") == {"questions": []}
    call = fake.calls[0]
    assert call["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert call["headers"] == {"Authorization": "Bearer test-key"}  # the key travels in a header only
    assert call["json"]["model"] == "openai/gpt-oss-120b" and call["json"]["response_format"] == {"type": "json_object"}
    assert llm.model_label("openai") == "Groq (cloud)"
    assert legal_facts()["cloud_ai"] == ["Groq"]  # the Privacy Policy names who receives the text
    assert llm.cloud_label() == "Groq · openai/gpt-oss-120b"


def test_models_that_refuse_json_mode_or_temperature_are_asked_plainly(groq):
    fake = groq((400, ""), (200, 'Here it is: {"score": 3}'))
    assert llm.complete_json("Score it.", "answer", task="evaluation") == {"score": 3}
    retry = fake.calls[1]["json"]
    assert "temperature" not in retry and "response_format" not in retry
    assert retry["messages"][0]["content"].endswith("Reply with the JSON object only.")


def test_failures_are_not_retried_endlessly_and_return_none(groq):
    fake = groq((400, ""), (429, ""))
    assert llm.complete_json("s", "u") is None
    assert len(fake.calls) == 2


def test_busy_local_model_hands_requests_to_the_cloud(monkeypatch):
    monkeypatch.setattr(settings, "ollama_url", "http://ollama.test")
    monkeypatch.setattr(llm, "_ollama_ready", lambda model: True)
    monkeypatch.setattr(settings, "ollama_parallel", 1)
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(settings, "openai_api_key", "test-key")
    monkeypatch.setattr(settings, "cloud_when_local_busy", True)
    assert llm.provider_for("follow_up") == "ollama:qwen3:4b"  # idle: local first, no data leaves the server
    monkeypatch.setattr(llm, "_local_running", 1)
    assert llm.provider_for("follow_up") == "openai" and not llm.local_busy("follow_up")
    monkeypatch.setattr(settings, "cloud_when_local_busy", False)
    assert llm.provider_for("follow_up") == "ollama:qwen3:4b" and llm.local_busy("follow_up")
    monkeypatch.setattr(settings, "cloud_when_local_busy", True)
    monkeypatch.setattr(settings, "openai_api_key", "")
    assert llm.provider_for("follow_up") == "ollama:qwen3:4b" and llm.local_busy("follow_up")  # no cloud: wait


@pytest.mark.parametrize("url, ok", [
    ("https://api.groq.com/openai/v1", True),
    ("http://127.0.0.1:3001/v1", True),       # a gateway on this machine
    ("http://localhost:3001/v1", True),
    ("http://api.example.com/v1", False),      # the key and answers would cross the network unencrypted
    ("ftp://api.example.com/v1", False),
])
def test_gateway_must_use_https_unless_on_this_machine(url, ok):
    if ok:
        assert Settings(openai_base_url=url).openai_base_url == url
    else:
        with pytest.raises(ValueError, match="OPENAI_BASE_URL"):
            Settings(openai_base_url=url)


def test_a_local_gateway_is_described_honestly(groq, monkeypatch):
    monkeypatch.setattr(settings, "openai_base_url", "http://127.0.0.1:3001/v1")
    assert "providers it forwards" in legal_facts()["cloud_ai"][0]
    assert llm.model_label("openai") == "AI gateway (cloud)"


def test_retired_model_names_are_not_the_defaults():
    defaults = Settings.model_fields
    assert defaults["gemini_model"].default == "gemini-flash-latest"
    assert defaults["openai_model"].default not in {"gpt-4o-mini", "gpt-4o-mini-2024-07-18"}
