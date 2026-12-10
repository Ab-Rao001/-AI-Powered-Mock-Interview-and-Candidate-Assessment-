import asyncio
from types import SimpleNamespace
from pathlib import Path

import pytest

from app.config import Settings, settings
from app.services import assessment
from app.services.documents import UploadTooLarge, read_upload


def setup_module():
    # Some tests here use the API; create the schema so this file also runs on its own.
    from app.database import Base, engine

    Base.metadata.create_all(bind=engine)


class MemoryUpload:
    def __init__(self, data):
        self.data = data
        self.requested = None

    async def read(self, size):
        self.requested = size
        return self.data[:size]


def test_test_database_and_storage_are_isolated():
    from app.database import engine
    from conftest import TEST_DATA_DIR, TEST_STORAGE

    assert Path(engine.url.database).resolve().parent == TEST_DATA_DIR.resolve()
    assert settings.storage_dir.resolve() == TEST_STORAGE.resolve()


def test_production_rejects_http_public_url():
    with pytest.raises(ValueError, match="PUBLIC_APP_URL must use HTTPS"):
        Settings(
            app_env="production",
            secret_key="a-long-random-test-key-that-is-not-deployed",
            expose_dev_tokens=False,
            database_url="postgresql+psycopg://user:pass@db:5432/app",
            smtp_host="smtp.example.com",
            smtp_user="sender",
            smtp_password="mail-secret",
            public_app_url="http://app.example.com",
            cors_origins="https://app.example.com",
        )


def test_production_requires_exact_host_and_turnstile_keys():
    base = {
        "app_env": "production",
        "secret_key": "a-long-random-test-key-that-is-not-deployed",
        "expose_dev_tokens": False,
        "database_url": "postgresql+psycopg://user:pass@db:5432/app",
        "smtp_host": "smtp.example.com",
        "smtp_user": "sender",
        "smtp_password": "mail-secret",
        "public_app_url": "https://app.example.com",
        "cors_origins": "https://app.example.com",
        "allowed_hosts": "app.example.com",
        "captcha_required": True,
        "turnstile_site_key": "site-key",
        "turnstile_secret_key": "secret-key",
        "operator_name": "Example Operator",
        "contact_email": "privacy@example.com",
    }
    assert Settings(**base).allowed_host_list == ["app.example.com"]
    with pytest.raises(ValueError, match="OPERATOR_NAME and CONTACT_EMAIL"):
        Settings(**{**base, "contact_email": ""})
    with pytest.raises(ValueError, match="ALLOWED_HOSTS must list"):
        Settings(**{**base, "allowed_hosts": "*"})


def test_upload_reader_stops_at_limit(monkeypatch):
    monkeypatch.setattr(settings, "max_upload_bytes", 3)
    accepted = MemoryUpload(b"abc")
    assert asyncio.run(read_upload(accepted)) == b"abc"
    assert accepted.requested == 4

    oversized = MemoryUpload(b"abcd" * 100)
    with pytest.raises(UploadTooLarge):
        asyncio.run(read_upload(oversized))
    assert oversized.requested == 4


def test_security_headers_and_public_captcha_enforcement(monkeypatch):
    from app import main
    from app.config import settings
    from app.services import captcha
    from fastapi.testclient import TestClient

    client = TestClient(main.app)
    response = client.get("/api/health")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"

    monkeypatch.setattr(settings, "captcha_required", True)
    rejected = client.post("/api/auth/register", json={"full_name": "Captcha User", "email": "captcha@example.com", "password": "password123", "accept_terms": True})
    assert rejected.status_code == 400
    monkeypatch.setattr(captcha.httpx, "post", lambda *args, **kwargs: SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"success": True}))
    monkeypatch.setattr(settings, "app_env", "testing")
    accepted = client.post("/api/auth/register", json={"full_name": "Captcha User", "email": "captcha@example.com", "password": "password123", "captcha_token": "valid-test-token", "accept_terms": True})
    assert accepted.status_code == 200


def test_private_api_routes_require_authentication():
    from app import main
    from fastapi.testclient import TestClient

    client = TestClient(main.app)
    checks = [
        ("GET", "/api/auth/me", None),
        ("PATCH", "/api/profile", {"full_name": "Another User"}),
        ("GET", "/api/resumes", None),
        ("GET", "/api/syllabi", None),
        ("GET", "/api/roles", None),
        ("GET", "/api/interviews", None),
        ("GET", "/api/interviews/reports/list", None),
        ("GET", "/api/dashboard", None),
        ("GET", "/api/notifications", None),
        ("POST", "/api/support", {"subject": "Help request", "body": "Please help with my account."}),
    ]
    for method, path, payload in checks:
        response = client.request(method, path, json=payload)
        assert response.status_code == 401, f"{method} {path} returned {response.status_code}"


@pytest.mark.parametrize(
    "model_result",
    [
        {"relevance": 101, "accuracy": 50, "completeness": 50, "communication": 50},
        {"relevance": "nan", "accuracy": 50, "completeness": 50, "communication": 50},
        ["not", "an", "object"],
    ],
)
def test_invalid_llm_scores_fall_back_to_local_rubric(monkeypatch, model_result):
    question = SimpleNamespace(question_text="Explain React state", reference_points="state changes")
    response = SimpleNamespace(
        id="response-1",
        answer_text="React state stores values that change over time and triggers a render.",
        transcript_confidence=1.0,
    )
    monkeypatch.setattr(assessment, "complete_json", lambda *_args, **_kw: None)
    expected = assessment.score_answer(question, response, "Technical")

    monkeypatch.setattr(assessment, "complete_json", lambda *_args, **_kw: model_result)
    actual = assessment.score_answer(question, response, "Technical")

    assert (
        actual.relevance,
        actual.accuracy,
        actual.completeness,
        actual.communication,
        actual.comments,
        actual.rewrite,
    ) == (
        expected.relevance,
        expected.accuracy,
        expected.completeness,
        expected.communication,
        expected.comments,
        expected.rewrite,
    )


def test_health_reports_an_unreachable_database(monkeypatch):
    from fastapi.testclient import TestClient

    import app.main as main
    from app import database

    client = TestClient(main.app)

    class Down:
        def connect(self):
            raise RuntimeError("database is down")

    monkeypatch.setattr(database, "engine", Down())
    response = client.get("/api/health")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}
