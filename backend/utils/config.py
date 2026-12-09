from pydantic import model_validator
from pydantic_settings import BaseSettings

DEV_JWT_SECRET = "dev-secret-change-me"


class Settings(BaseSettings):
    database_url: str = "sqlite:///./autointel.db"
    firebase_credentials_path: str = "./firebase-service-account.json"
    llm_provider: str = "openai"  # "openai" or "gemini"
    openai_api_key: str = ""
    # Base or fine-tuned OpenAI model used for explanations. Point this at a
    # fine-tuned model id (e.g. "ft:gpt-4o-mini-...") to use it in production.
    openai_model: str = "gpt-4o-mini"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash"

    # --- LLM request behaviour -------------------------------------------
    # Bump this whenever the prompt or the diagnosis contract changes: it is
    # stamped on every answer and will key the diagnosis cache.
    prompt_version: str = "2026.12.09-1"
    llm_timeout_s: float = 30.0
    llm_max_retries: int = 2
    llm_retry_base_delay_s: float = 0.5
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

    # JWT signing secret for email/password auth. The default only works in
    # development; any other ENVIRONMENT refuses to start with it (see below).
    jwt_secret: str = DEV_JWT_SECRET
    jwt_expire_minutes: int = 60 * 24 * 30  # 30 days
    environment: str = "development"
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
    play_package_name: str = "com.autointel.mobile"
    # Service-account JSON (inline, or a file path) with access to the Play
    # Developer API. Empty means purchases can't be verified, so none are granted.
    play_service_account_json: str = ""
    play_product_ids: str = "autointel_pro_monthly"

    @property
    def play_product_id_list(self) -> list[str]:
        return [item.strip() for item in self.play_product_ids.split(",") if item.strip()]

    class Config:
        env_file = ".env"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @model_validator(mode="after")
    def _require_real_secrets_outside_dev(self):
        # Fail secure: a known signing key lets anyone forge a login token, so
        # crashing at startup is better than running with it.
        if self.environment != "development":
            if self.jwt_secret == DEV_JWT_SECRET or len(self.jwt_secret) < 32:
                raise ValueError(
                    "JWT_SECRET must be set to a random value of at least 32 characters "
                    f"when ENVIRONMENT={self.environment!r}"
                )
            if self.auth_disabled:
                raise ValueError("AUTH_DISABLED is only allowed when ENVIRONMENT=development")
        return self


settings = Settings()
