from pathlib import Path
from urllib.parse import urlparse

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
STORAGE_DIR = BASE_DIR / "storage"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(BASE_DIR.parent / ".env"), extra="ignore")

    app_name: str = "InterviewAI"
    app_env: str = "development"
    secret_key: str = "dev-change-me-interviewai-secret"
    access_token_minutes: int = 60 * 24
    database_url: str = f"sqlite:///{(BASE_DIR / 'interviewai.db').as_posix()}"
    storage_dir: Path = BASE_DIR / "storage"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    allowed_hosts: str = "localhost,127.0.0.1,testserver"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "noreply@interviewai.local"
    public_app_url: str = "http://localhost:5173"
    expose_dev_tokens: bool = True
    # Cloud language models, tried in CLOUD_ORDER when the local model is down, busy or fails; each needs its key.
    # Groq: free tier, does not train on or keep the text (console.groq.com/docs/your-data).
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    # OpenRouter: openrouter/free picks one of its current free models; requests only go to providers that do not
    # collect the text (data_collection: deny). Free use is limited to 50 requests a day ($10 credit: 1,000).
    openrouter_api_key: str = ""
    openrouter_model: str = "openrouter/free"
    # Gemini before OpenRouter: a free Gemini key only writes questions, so CVs and answers still go Groq, then
    # OpenRouter, while question writing gets Gemini's quick reply before OpenRouter's slower free models.
    cloud_order: str = "groq,gemini,openrouter,openai"
    # A free Gemini key: Google may use what it receives to improve its products, and its terms say not to send
    # personal information, so it only writes questions from role descriptions, research and news; never CVs,
    # uploads or answers. False once billing is enabled on the key's Google Cloud project.
    gemini_free_tier: bool = True
    openai_api_key: str = ""
    # Any OpenAI-compatible API, not only OpenAI (e.g. Mistral: https://api.mistral.ai/v1), with that provider's
    # key and model name. HTTPS only; plain HTTP is accepted for a gateway on this machine.
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-6-luna"        # OpenAI's replacement for gpt-4o-mini (shut down 2027-01-14)
    gemini_api_key: str = ""
    # Tried in order: Google's alias for its current Flash model (2.0 Flash shut down 2026-06-01), then Flash-Lite,
    # which Google recommends for new projects, when the alias is overloaded ("high demand") or retired.
    gemini_model: str = "gemini-flash-latest,gemini-3.5-flash-lite"
    llm_timeout_seconds: float = 30         # the whole cloud reply, not just each read: then the next provider
    # With a cloud key set, a request goes to the cloud when the local model is already busy, instead of waiting
    # in line (up to minutes on a CPU) or falling back to non-AI wording. False: the cloud only when Ollama is down.
    cloud_when_local_busy: bool = True
    # Local LLMs through Ollama (http://127.0.0.1:11434). Empty disables them.
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_main_model: str = "qwen3:4b"     # CV analysis, questions, follow-ups, evaluation
    ollama_light_model: str = "gemma3:4b"   # topic extraction, report summaries
    ollama_timeout_seconds: float = 180     # CPU inference is slow
    ollama_context: int = 6144
    ollama_threads: int = 0                 # 0 = Ollama default; all cores is ~10% faster on hybrid CPUs
    ollama_parallel: int = 1                # requests Ollama runs at once (its OLLAMA_NUM_PARALLEL); 1 on a CPU
    # Who scores answers: "model" (trained classifier, measured accuracy; LLM writes the feedback)
    # or "llm" (Qwen3 scores all six criteria; use once the fine-tuned evaluator beats the classifier).
    answer_scorer: str = "model"
    # Speech recognition (faster-whisper, runs locally)
    whisper_model: str = "small"
    # Contact (project URL or email) sent in the User-Agent of outgoing requests. Wikipedia rejects
    # automated requests without one, so live Wikipedia research needs it.
    http_contact: str = ""
    whisper_enabled: bool = True
    # Optional live web search for role research. Off unless a key is configured.
    tavily_api_key: str = ""
    # Recent Pakistan news for current-affairs questions in government interviews, read from the RSS feeds of trusted
    # news organisations (app/services/news.py). Free, no key. Set to false to turn it off.
    news_feeds_enabled: bool = True
    # Local trained models (app/ml). The embedding model is fetched once into ml_cache_dir.
    ml_enabled: bool = True
    ml_cache_dir: Path = BASE_DIR / "ml" / "cache"
    max_upload_bytes: int = 10 * 1024 * 1024
    login_max_attempts: int = 5
    login_lock_minutes: int = 15
    # Who runs this service and how to reach them: shown in the Privacy Policy and Terms. Required in production.
    operator_name: str = ""
    operator_address: str = ""
    contact_email: str = ""
    # How long database backups are kept (scripts/backup.py); stated in the Privacy Policy.
    backup_retention_days: int = 14
    captcha_required: bool = False
    turnstile_site_key: str = ""
    turnstile_secret_key: str = ""

    @property
    def cloud_order_list(self) -> list[str]:
        return [p.strip().lower() for p in self.cloud_order.split(",") if p.strip()]

    @model_validator(mode="after")
    def check_ai_gateway(self):
        unknown = set(self.cloud_order_list) - {"groq", "openrouter", "gemini", "openai"}
        if unknown:
            raise ValueError(f"CLOUD_ORDER may only list groq, openrouter, gemini and openai (not {', '.join(sorted(unknown))})")
        url = urlparse(self.openai_base_url)
        local = (url.hostname or "").lower() in {"localhost", "127.0.0.1", "::1"}
        if url.scheme != "https" and not (url.scheme == "http" and local):
            raise ValueError("OPENAI_BASE_URL must use HTTPS (plain HTTP only for a gateway on this machine)")
        return self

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
        host = urlparse(self.public_app_url).hostname
        if not self.allowed_host_list or "*" in self.allowed_host_list or (host and host.lower() not in self.allowed_host_list):
            issues.append("ALLOWED_HOSTS must list the deployed application host without a wildcard")
        if not self.captcha_required or not self.turnstile_site_key or not self.turnstile_secret_key:
            issues.append("CAPTCHA_REQUIRED, TURNSTILE_SITE_KEY, and TURNSTILE_SECRET_KEY are required in production")
        if not self.operator_name.strip() or "@" not in self.contact_email:
            issues.append("OPERATOR_NAME and CONTACT_EMAIL are required (they appear in the Privacy Policy and Terms)")
        if any("localhost" in origin or "127.0.0.1" in origin for origin in self.cors_origin_list):
            issues.append("CORS_ORIGINS must not contain localhost in production")
        public_origin = urlparse(self.public_app_url)
        expected_origin = f"{public_origin.scheme}://{public_origin.netloc}"
        if expected_origin not in self.cors_origin_list or any(not origin.startswith("https://") for origin in self.cors_origin_list):
            issues.append("CORS_ORIGINS must contain only HTTPS origins and include PUBLIC_APP_URL")
        if issues:
            raise ValueError("Invalid production configuration: " + "; ".join(issues))
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def allowed_host_list(self) -> list[str]:
        return [host.strip().lower() for host in self.allowed_hosts.split(",") if host.strip()]


settings = Settings()
STORAGE_DIR = settings.storage_dir
STORAGE_DIR.mkdir(parents=True, exist_ok=True)
(STORAGE_DIR / "resumes").mkdir(exist_ok=True)
(STORAGE_DIR / "syllabi").mkdir(exist_ok=True)
(STORAGE_DIR / "reports").mkdir(exist_ok=True)
