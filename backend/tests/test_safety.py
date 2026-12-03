import asyncio
from types import SimpleNamespace
from pathlib import Path

import pytest

from app.config import Settings, settings
from app.services import assessment
from app.services.documents import UploadTooLarge, read_upload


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


def test_upload_reader_stops_at_limit(monkeypatch):
    monkeypatch.setattr(settings, "max_upload_bytes", 3)
    accepted = MemoryUpload(b"abc")
    assert asyncio.run(read_upload(accepted)) == b"abc"
    assert accepted.requested == 4

    oversized = MemoryUpload(b"abcd" * 100)
    with pytest.raises(UploadTooLarge):
        asyncio.run(read_upload(oversized))
    assert oversized.requested == 4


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
    monkeypatch.setattr(assessment, "complete_json", lambda *_args: None)
    expected = assessment.score_answer(question, response, "Technical")

    monkeypatch.setattr(assessment, "complete_json", lambda *_args: model_result)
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
