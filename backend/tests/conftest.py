import os
import shutil
import tempfile
from pathlib import Path

import pytest


TEST_DATA_DIR = Path(tempfile.mkdtemp(prefix="interviewai-tests-"))
TEST_DB = TEST_DATA_DIR / "interviewai.db"
TEST_STORAGE = TEST_DATA_DIR / "storage"
os.environ.update(
    {
        "APP_ENV": "testing",
        "DATABASE_URL": f"sqlite:///{TEST_DB.as_posix()}",
        "STORAGE_DIR": str(TEST_STORAGE),
        "SECRET_KEY": "isolated-test-secret-key-not-for-deployment",
        "EXPOSE_DEV_TOKENS": "true",
        "OPENAI_API_KEY": "",
        "GEMINI_API_KEY": "",
        "GROQ_API_KEY": "",
        "OPENROUTER_API_KEY": "",
        # Trained models are exercised in test_ml.py; elsewhere tests cover the fallbacks deterministically.
        "ML_ENABLED": "false",
        "OLLAMA_URL": "",
        # Tests run with the shipped defaults, whatever this machine's .env selects (e.g. a fine-tuned model).
        "OLLAMA_MAIN_MODEL": "qwen3:4b",
        "OLLAMA_LIGHT_MODEL": "gemma3:4b",
        "ANSWER_SCORER": "model",
        "WHISPER_ENABLED": "false",
        "SMTP_HOST": "",
        "SMTP_USER": "",
        "SMTP_PASSWORD": "",
        "LOGIN_MAX_ATTEMPTS": "5",
        "LOGIN_LOCK_MINUTES": "15",
    }
)


@pytest.fixture(autouse=True)
def disable_external_research(monkeypatch):
    from app.services import news, research

    monkeypatch.setattr(research, "fetch_wikipedia", lambda _role_name: None)
    monkeypatch.setattr(news, "_fetch", lambda _feed: [])  # no news feeds are read during tests
    news._cache.update(at=0.0, items=[])
    from app.services import llm

    monkeypatch.setattr(llm, "_resting", {})  # cloud providers rested by one test are not skipped in the next


@pytest.fixture(scope="session", autouse=True)
def remove_test_data_after_session():
    yield
    from app.database import engine

    engine.dispose()
    shutil.rmtree(TEST_DATA_DIR, ignore_errors=True)
