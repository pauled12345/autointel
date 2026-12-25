import os

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "sqlite:///./autointel.db"
    # --- Firebase Authentication -------------------------------------------
    # Service account for the Firebase Admin SDK, used to verify the ID tokens
    # the app sends. Either the JSON itself (FIREBASE_CREDENTIALS_JSON, how
    # Render takes it) or a path to the file.
    firebase_credentials_json: str = ""
    firebase_credentials_path: str = "./firebase-service-account.json"
    # Email/password accounts must click the verification link before the API
    # serves them. Google accounts are verified by Google.
    firebase_require_verified_email: bool = True
    # Account deletion needs a real sign-in within this many seconds.
    reauth_max_age_s: int = 300
    llm_provider: str = "openai"  # "openai" or "gemini"
    openai_api_key: str = ""
    # Base or fine-tuned OpenAI model used for explanations and chat.
    # gpt-4o-mini and the GPT-4.1 models stop working in the API on
    # 2027-01-14; OpenAI names gpt-6-luna as their replacement.
    openai_model: str = "gpt-6-luna"
    # Reasoning effort for OpenAI reasoning models ("none", "low", "medium",
    # "high", ...). "none" answers fastest and cheapest, like gpt-4o-mini did,
    # and is the only level that still accepts `temperature`. Leave empty for
    # older non-reasoning models, which reject the parameter.
    openai_reasoning_effort: str = "none"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash"

    # --- LLM request behaviour -------------------------------------------
    # Bump this whenever the prompt or the diagnosis contract changes: it is
    # stamped on every answer and will key the diagnosis cache.
    prompt_version: str = "2026.12.25-1"
    llm_timeout_s: float = 30.0
    llm_max_retries: int = 2
    llm_retry_base_delay_s: float = 0.5
    # Wall-clock budget for one answer, retries included. No new attempt
    # starts if it could run past this. The app waits up to 120 s, and a
    # Render cold start can take about 40 s of that.
    llm_total_budget_s: float = 60.0
    # Open the breaker after this many consecutive failed calls, then let one
    # probe through after the cooldown.
    llm_breaker_threshold: int = 5
    llm_breaker_cooldown_s: float = 60.0

    # --- Retrieval (see RAG.md) ------------------------------------------
    # Stay off until the knowledge base and retrieval path exist; when off the
    # backend behaves exactly as it does today.
    rag_enabled: bool = False
    embedding_model: str = "gemini-embedding-001"
    embedding_dim: int = 768
    rag_top_k: int = 6
    rag_min_similarity: float = 0.45

    # Render sets RENDER=true on its services, so a service made there without
    # ENVIRONMENT still gets the production checks. Locally it stays
    # "development".
    environment: str = Field(
        default_factory=lambda: "production" if os.environ.get("RENDER") else "development"
    )
    # Create missing tables with SQLAlchemy at startup. Unset means "only in
    # development"; everywhere else the schema comes from `alembic upgrade head`
    # (run by start.sh before the server starts).
    db_auto_create: bool | None = None
    # Browser origins allowed to call the API, comma-separated. The Flutter
    # app is native and ignores CORS, so the default allows no browser origin.
    cors_origins: str = ""
    # When true, endpoints skip Firebase token verification and run as a local
    # "dev-user". Useful for local development without a Firebase project.
    auth_disabled: bool = False

    # --- Billing (Google Play subscriptions) -----------------------------
    # Everyone gets Pro. For the Play closed test, so testers can use the AI
    # features without paying. Turn off before the public launch.
    beta_all_pro: bool = False

    # AI cost controls, per user. Daily allowances reset at midnight UTC and
    # count only real model calls (cached diagnoses are free). 0 = unlimited.
    ai_chat_daily_limit: int = 50
    ai_diagnosis_daily_limit: int = 100
    # Burst limit for chat, so a stuck client can't burn the day in a minute.
    ai_chat_per_minute: int = 6
    play_package_name: str = "com.autointel.mobile"
    # Service-account JSON (inline, or a file path) with access to the Play
    # Developer API. Empty means purchases can't be verified, so none are granted.
    play_service_account_json: str = ""
    play_product_ids: str = "autointel_pro_monthly"

    # --- Notifications ---------------------------------------------------
    # How often the API itself checks for overdue services and sends
    # reminders (services/reminder_scheduler.py). 0 turns it off, e.g. when an
    # external scheduler runs `python -m scripts.send_reminders` instead.
    maintenance_reminder_interval_hours: float = 6.0

    @property
    def play_product_id_list(self) -> list[str]:
        return [item.strip() for item in self.play_product_ids.split(",") if item.strip()]

    class Config:
        env_file = ".env"
        # Old .env files still carry JWT_SECRET from the pre-Firebase login.
        extra = "ignore"

    @property
    def should_auto_create_tables(self) -> bool:
        if self.db_auto_create is not None:
            return self.db_auto_create
        return self.environment == "development"

    @field_validator("database_url")
    @classmethod
    def _sqlalchemy_scheme(cls, value: str) -> str:
        # Heroku/Render-style URLs use postgres://, which SQLAlchemy 2 rejects.
        if value.startswith("postgres://"):
            return "postgresql://" + value[len("postgres://"):]
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @model_validator(mode="after")
    def _require_real_secrets_outside_dev(self):
        # Fail secure: without a service account no token can be verified, and
        # the auth bypass would let anyone act as one shared user. Crashing at
        # startup is better than running like that.
        if self.environment != "development":
            if self.auth_disabled:
                raise ValueError("AUTH_DISABLED is only allowed when ENVIRONMENT=development")
            if not self.firebase_credentials_json.strip() and not os.path.isfile(
                self.firebase_credentials_path
            ):
                raise ValueError(
                    "FIREBASE_CREDENTIALS_JSON (or a file at FIREBASE_CREDENTIALS_PATH) is required "
                    f"when ENVIRONMENT={self.environment!r}"
                )
        return self


settings = Settings()
