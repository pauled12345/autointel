from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_JWT_SECRET = "dev-secret-change-me"

ENVIRONMENTS = ("development", "test", "staging", "production")


class Settings(BaseSettings):
    # extra="ignore": a stale key in someone's .env (e.g. the removed
    # AUTH_DISABLED) must not stop the API from starting.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./autointel.db"
    # Postgres connection pool. Neon closes idle connections after a few
    # minutes, so connections are recycled well before that.
    db_pool_size: int = 5
    db_max_overflow: int = 5
    db_pool_recycle_s: int = 280
    db_pool_timeout_s: int = 10
    # Create missing tables with SQLAlchemy at startup. None means "only in
    # development/test". Staging and production get their schema from Alembic
    # (`alembic upgrade head`, run by the start command in render.yaml).
    auto_create_schema: bool | None = None

    llm_provider: str = "openai"  # "openai" or "gemini"
    openai_api_key: str = ""
    # Base or fine-tuned OpenAI model used for explanations. Point this at a
    # fine-tuned model id (e.g. "ft:gpt-4o-mini-...") to use it in production.
    openai_model: str = "gpt-4o-mini"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash"

    # --- LLM request behaviour -------------------------------------------
    # Bump this whenever the prompt or the diagnosis contract changes: it is
    # stamped on every answer and keys the diagnosis cache.
    prompt_version: str = "2026.12.09-2"
    llm_timeout_s: float = 30.0
    llm_max_retries: int = 2
    llm_retry_base_delay_s: float = 0.5
    # Open the breaker after this many consecutive failed calls, then let one
    # probe through after the cooldown.
    llm_breaker_threshold: int = 5
    llm_breaker_cooldown_s: float = 60.0
    # Cost guards: LLM-backed requests per user per day (0 disables a cap).
    llm_daily_diagnoses_per_user: int = 100
    llm_daily_chats_per_user: int = 100
    # Chat input bounds, so one request can't send an arbitrarily large prompt.
    chat_max_messages: int = 30
    chat_max_message_chars: int = 4000

    # --- Retrieval (see RAG.md) ------------------------------------------
    rag_enabled: bool = False
    embedding_model: str = "gemini-embedding-001"
    embedding_dim: int = 768
    rag_top_k: int = 6
    rag_min_similarity: float = 0.45
    # RRF arm weights. The exact arm is weighted so a known code always wins.
    rag_weight_exact: float = 3.0
    rag_weight_vec: float = 1.0
    rag_weight_fts: float = 1.0

    # --- Auth -------------------------------------------------------------
    # JWT signing secret. The default only works in development/test; any
    # other ENVIRONMENT refuses to start with it (see below).
    jwt_secret: str = DEV_JWT_SECRET
    jwt_expire_minutes: int = 60 * 24 * 30  # 30 days
    jwt_issuer: str = "autointel-api"
    environment: str = "development"
    # Browser origins allowed to call the API, comma-separated. The Flutter
    # app is native and ignores CORS, so the default allows no browser origin.
    cors_origins: str = ""
    # Behind a reverse proxy (Render) the client address is in
    # X-Forwarded-For. Only trust that header when a proxy is known to set it.
    trust_proxy_headers: bool = False
    # Rate limits: attempts per window. Per client IP and per email address,
    # so neither one IP nor a botnet against one account can brute-force.
    auth_rate_window_s: int = 900
    login_attempts_per_ip: int = 30
    login_attempts_per_email: int = 10
    register_attempts_per_ip: int = 10

    # --- Billing (Google Play subscriptions) -----------------------------
    # Everyone gets Pro. For the Play closed test, so testers can use the AI
    # features without paying. MUST be false for the public launch.
    beta_all_pro: bool = False
    play_package_name: str = "com.autointel.mobile"
    # Service-account JSON (inline, or a file path) with access to the Play
    # Developer API. Empty means purchases can't be verified, so none are granted.
    play_service_account_json: str = ""
    play_product_ids: str = "autointel_pro_monthly"
    # Shared secret on the Pub/Sub push URL for Real-time Developer
    # Notifications (/billing/play/rtdn?token=...). Empty disables the endpoint.
    play_rtdn_token: str = ""
    # When Pro has lapsed, /billing/plan re-checks the purchase with Google at
    # most this often, so a renewal is picked up even if a notification is lost.
    play_recheck_interval_s: int = 3600

    # --- Observability ----------------------------------------------------
    log_level: str = "INFO"
    log_format: str = "json"  # "json" or "text"

    @property
    def play_product_id_list(self) -> list[str]:
        return [item.strip() for item in self.play_product_ids.split(",") if item.strip()]

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def is_dev(self) -> bool:
        return self.environment in ("development", "test")

    @property
    def should_auto_create_schema(self) -> bool:
        if self.auto_create_schema is None:
            return self.is_dev
        return self.auto_create_schema

    @property
    def rag_weights(self) -> dict[str, float]:
        return {"exact": self.rag_weight_exact, "vec": self.rag_weight_vec, "fts": self.rag_weight_fts}

    @model_validator(mode="after")
    def _require_real_secrets_outside_dev(self):
        if self.environment not in ENVIRONMENTS:
            raise ValueError(f"ENVIRONMENT must be one of {', '.join(ENVIRONMENTS)}")
        if self.jwt_expire_minutes <= 0:
            raise ValueError("JWT_EXPIRE_MINUTES must be positive")
        # Fail secure: a known signing key lets anyone forge a login token, so
        # crashing at startup is better than running with it.
        if not self.is_dev:
            if self.jwt_secret == DEV_JWT_SECRET or len(self.jwt_secret) < 32:
                raise ValueError(
                    "JWT_SECRET must be set to a random value of at least 32 characters "
                    f"when ENVIRONMENT={self.environment!r}"
                )
            if self.database_url.startswith("sqlite") and self.environment == "production":
                raise ValueError("DATABASE_URL must point at Postgres when ENVIRONMENT=production")
        return self


settings = Settings()
