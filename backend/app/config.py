from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
STORAGE_DIR = BASE_DIR / "storage"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(BASE_DIR.parent / ".env"), extra="ignore")

    app_name: str = "InterviewAI"
    app_env: str = "development"
    secret_key: str = "dev-change-me-interviewai-secret"
    algorithm: str = "HS256"
    access_token_minutes: int = 60 * 24
    database_url: str = f"sqlite:///{(BASE_DIR / 'interviewai.db').as_posix()}"
    storage_dir: Path = BASE_DIR / "storage"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "noreply@interviewai.local"
    public_app_url: str = "http://localhost:5173"
    expose_dev_tokens: bool = True
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.0-flash"
    max_upload_bytes: int = 10 * 1024 * 1024
    login_max_attempts: int = 5
    login_lock_minutes: int = 15

    @model_validator(mode="after")
    def require_production_configuration(self):
        if self.app_env.lower() not in {"production", "prod"}:
            return self
        issues = []
        if len(self.secret_key) < 32 or self.secret_key.startswith("dev-change-me"):
            issues.append("SECRET_KEY must be a random value with at least 32 characters")
        if self.expose_dev_tokens:
            issues.append("EXPOSE_DEV_TOKENS must be false")
        if not self.smtp_host or not self.smtp_user or not self.smtp_password:
            issues.append("SMTP_HOST, SMTP_USER, and SMTP_PASSWORD are required")
        if self.database_url.startswith("sqlite"):
            issues.append("DATABASE_URL must use PostgreSQL")
        if not self.public_app_url.startswith("https://"):
            issues.append("PUBLIC_APP_URL must use HTTPS")
        if "localhost" in self.public_app_url or "127.0.0.1" in self.public_app_url:
            issues.append("PUBLIC_APP_URL must point to the deployed application")
        if any("localhost" in origin or "127.0.0.1" in origin for origin in self.cors_origin_list):
            issues.append("CORS_ORIGINS must not contain localhost in production")
        if issues:
            raise ValueError("Invalid production configuration: " + "; ".join(issues))
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
STORAGE_DIR = settings.storage_dir
STORAGE_DIR.mkdir(parents=True, exist_ok=True)
(STORAGE_DIR / "resumes").mkdir(exist_ok=True)
(STORAGE_DIR / "syllabi").mkdir(exist_ok=True)
(STORAGE_DIR / "reports").mkdir(exist_ok=True)
