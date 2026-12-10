"""Cloud language models: Groq and OpenRouter free tiers, Gemini, any OpenAI-compatible provider (OPENAI_BASE_URL),
failing over between them, the plain retry for models that refuse JSON mode or a temperature, using the cloud while
the local model is busy, keeping personal text away from a free Gemini key, and naming every provider to users."""
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.config import Settings, settings
from app.database import Base, engine
from app.legal import TERMS_VERSION, legal_facts, terms_version
from app.services import llm, questions


def setup_module():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)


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
        monkeypatch.setattr(llm, "_post", lambda url, headers, body: fake.post(url, headers=headers, json=body))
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
    assert defaults["gemini_model"].default.startswith("gemini-flash-latest,")
    assert defaults["openai_model"].default not in {"gpt-4o-mini", "gpt-4o-mini-2024-07-18"}


@pytest.fixture
def clouds(monkeypatch):
    """Groq, OpenRouter and Gemini keys set; replies chosen per provider."""
    monkeypatch.setattr(settings, "ollama_url", "")
    monkeypatch.setattr(settings, "groq_api_key", "groq-test")
    monkeypatch.setattr(settings, "openrouter_api_key", "openrouter-test")
    monkeypatch.setattr(settings, "gemini_api_key", "gemini-test")
    monkeypatch.setattr(settings, "openai_api_key", "")
    calls = []

    def install(groq=(200, '{"ok": "groq"}'), openrouter=(200, '{"ok": "openrouter"}'), gemini=None):
        replies = {"api.groq.com": groq, "openrouter.ai": openrouter}

        def post(url, headers=None, json=None, **_):
            host = httpx.URL(url).host
            calls.append({"host": host, "json": json, "headers": headers})
            status, content = replies[host]
            body = {"choices": [{"message": {"content": content}}]} if status == 200 else {"error": {}}
            return httpx.Response(status, json=body, request=httpx.Request("POST", url))
        monkeypatch.setattr(llm, "_post", lambda url, headers, body: post(url, headers=headers, json=body))
        monkeypatch.setattr(llm, "_gemini", lambda system, user: calls.append({"host": "gemini", "user": user}) or (gemini or {"ok": "gemini"}))
        return calls
    return install


def test_groq_first_then_openrouter_when_its_limit_is_reached(clouds):
    calls = clouds(groq=(429, ""))
    assert llm.complete_json("s", "answer text", task="evaluation") == {"ok": "openrouter"}
    assert [c["host"] for c in calls] == ["api.groq.com", "openrouter.ai"]
    groq, openrouter = calls[0]["json"], calls[1]["json"]
    assert groq["model"] == "openai/gpt-oss-120b" and calls[0]["headers"] == {"Authorization": "Bearer groq-test"}
    assert openrouter["model"] == "openrouter/free"
    assert openrouter["provider"] == {"data_collection": "deny"}  # only providers that do not keep or train on the text
    assert llm.last_model("evaluation") == "openrouter"
    calls.clear()
    assert llm.complete_json("s", "next answer", task="evaluation") == {"ok": "openrouter"}
    assert [c["host"] for c in calls] == ["openrouter.ai"]  # Groq rests after its limit instead of failing every request


def test_free_gemini_never_receives_personal_text(clouds, monkeypatch):
    calls = clouds(groq=(500, ""), openrouter=(429, ""))
    assert llm.complete_json("s", "my answer", task="evaluation") is None  # answers: not to Gemini
    assert "gemini" not in [c["host"] for c in calls]
    monkeypatch.setattr(llm, "_resting", {})
    calls.clear()
    assert llm.complete_json("s", "Role: Civil Services", task="government_questions") == {"ok": "gemini"}
    assert [c["host"] for c in calls] == ["api.groq.com", "gemini"]  # questions: Gemini's quick reply before OpenRouter
    monkeypatch.setattr(llm, "_resting", {})
    calls.clear()
    assert llm.complete_json("s", "CV: ...", task="questions", personal=True) is None
    assert "gemini" not in [c["host"] for c in calls]
    monkeypatch.setattr(settings, "groq_api_key", "")
    monkeypatch.setattr(settings, "openrouter_api_key", "")
    assert not llm.llm_available("evaluation") and llm.llm_available("government_questions")
    monkeypatch.setattr(settings, "gemini_free_tier", False)  # billing enabled: Google's paid terms apply
    assert llm.llm_available("evaluation")


def test_question_writing_with_a_cv_or_uploads_counts_as_personal(monkeypatch):
    seen = []
    monkeypatch.setattr(questions, "complete_json", lambda *a, **k: seen.append(k.get("personal")) or None)
    role = SimpleNamespace(id="r", role_name="Backend Developer", category="technical", requirements="Python, SQL")
    interview = SimpleNamespace(id="i", interview_type="Technical", difficulty="Intermediate", duration_minutes=15,
                                question_source="mixed", selected_topics="[]", coding_language="Python")
    resume = SimpleNamespace(extracted_text="Built payment APIs in Python and PostgreSQL at a fintech in Lahore.")
    questions._from_llm(role, interview, None, None, [], [], 3)
    questions._from_llm(role, interview, resume, None, [], [], 3)
    questions._from_llm(role, interview, None, None, [], [{"topic": "SQL", "text": "My notes on joins."}], 3)
    assert seen == [False, True, True]


def test_local_failure_falls_back_to_the_cloud(clouds, monkeypatch):
    calls = clouds()
    monkeypatch.setattr(settings, "ollama_url", "http://ollama.test")
    monkeypatch.setattr(llm, "_ollama_ready", lambda model: True)

    def broken(*_a, **_k):
        raise ValueError("reply cut off")
    monkeypatch.setattr(llm, "_ollama", broken)
    assert llm.provider_for("evaluation") == "ollama:qwen3:4b"  # local first
    assert llm.complete_json("s", "u", task="evaluation") == {"ok": "groq"}
    assert [c["host"] for c in calls] == ["api.groq.com"]


def test_cloud_order_is_configurable_and_checked(clouds, monkeypatch):
    calls = clouds()
    monkeypatch.setattr(settings, "cloud_order", "openrouter,groq")
    assert llm.complete_json("s", "u", task="evaluation") == {"ok": "openrouter"}
    with pytest.raises(ValueError, match="CLOUD_ORDER"):
        Settings(cloud_order="groq,claude")
    assert "Groq · openai/gpt-oss-120b" in llm.cloud_label() and calls


def test_new_ai_providers_are_named_and_accounts_asked_to_accept_again(clouds, monkeypatch):
    client = TestClient(main.app)
    monkeypatch.setattr(settings, "groq_api_key", "")
    monkeypatch.setattr(settings, "openrouter_api_key", "")
    monkeypatch.setattr(settings, "gemini_api_key", "")
    assert terms_version() == TERMS_VERSION
    reg = client.post("/api/auth/register", json={"full_name": "Policy Reader", "email": "policy-reader@example.com",
                                                   "password": "password123", "accept_terms": True})
    token = client.post("/api/auth/verify-email", json={"token": reg.json()["verification_token"]}).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/auth/me", headers=headers).json()["terms_accepted"] is True

    monkeypatch.setattr(settings, "groq_api_key", "groq-test")
    monkeypatch.setattr(settings, "gemini_api_key", "gemini-test")
    facts = client.get("/api/auth/legal").json()
    assert facts["cloud_ai"] == ["Groq"] and facts["cloud_ai_questions"] == ["Google Gemini"]
    assert facts["terms_version"].startswith(TERMS_VERSION + ".") and facts["terms_date"] == TERMS_VERSION
    assert client.get("/api/auth/me", headers=headers).json()["terms_accepted"] is False  # a new recipient of CVs
    assert client.post("/api/auth/accept-terms", headers=headers).json()["terms_accepted"] is True


def test_an_overloaded_gemini_model_hands_over_to_the_next(monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "gemini-test")
    monkeypatch.setattr(settings, "gemini_model", "gemini-flash-latest, gemini-3.5-flash-lite")
    seen = []

    def post(url, headers=None, json=None, **_):
        seen.append(url.split("/models/")[1].split(":")[0])
        if len(seen) == 1:
            return httpx.Response(503, json={"error": {"message": "high demand"}}, request=httpx.Request("POST", url))
        body = {"candidates": [{"content": {"parts": [{"text": '```json\n{"question": "q"}\n```'}]}}]}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))
    monkeypatch.setattr(llm, "_post", lambda url, headers, body: post(url, headers=headers, json=body))
    assert llm._gemini("s", "u") == {"question": "q"}
    assert seen == ["gemini-flash-latest", "gemini-3.5-flash-lite"]
    seen.clear()
    monkeypatch.setattr(settings, "gemini_model", "gemini-flash-latest")
    with pytest.raises(httpx.HTTPStatusError):  # no backup: the chain moves on to the next provider
        llm._gemini("s", "u")


def test_a_slow_reply_is_cut_off_at_the_deadline(monkeypatch):
    """A gateway that sends keep-alive spaces while a slow model thinks must not keep a candidate waiting."""
    clock = [0.0]
    monkeypatch.setattr(llm.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(settings, "llm_timeout_seconds", 30)

    class Stream:
        status_code, headers, request = 200, {}, httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def iter_bytes(self):
            while True:
                clock[0] += 10
                yield b" "
    monkeypatch.setattr(llm.httpx, "stream", lambda *a, **k: Stream())
    with pytest.raises(httpx.ReadTimeout):
        llm._post("https://openrouter.ai/api/v1/chat/completions", {}, {})
    assert clock[0] <= 40


def test_a_complete_reply_is_returned_as_a_response(monkeypatch):
    class Stream:
        status_code, headers, request = 429, {"content-type": "application/json"}, httpx.Request("POST", "https://api.groq.com/x")

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def iter_bytes(self):
            yield b'{"error": '
            yield b'{"message": "limit"}}'
    monkeypatch.setattr(llm.httpx, "stream", lambda *a, **k: Stream())
    response = llm._post("https://api.groq.com/x", {}, {})
    assert response.status_code == 429 and response.json() == {"error": {"message": "limit"}}
    with pytest.raises(httpx.HTTPStatusError):
        response.raise_for_status()
