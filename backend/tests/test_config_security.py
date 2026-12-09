import pytest
from pydantic import ValidationError

from utils.config import DEV_JWT_SECRET, Settings

STRONG = "x" * 48


def _settings(**overrides) -> Settings:
    # _env_file=None keeps the developer's real backend/.env out of the test.
    return Settings(_env_file=None, **overrides)


def test_development_allows_the_dev_secret():
    assert _settings(environment="development").jwt_secret == DEV_JWT_SECRET


@pytest.mark.parametrize("secret", [DEV_JWT_SECRET, "short", ""])
def test_production_refuses_weak_jwt_secret(secret):
    with pytest.raises(ValidationError, match="JWT_SECRET"):
        _settings(environment="production", jwt_secret=secret, database_url="postgresql://u@h/db")


def test_production_accepts_a_strong_secret():
    settings = _settings(environment="production", jwt_secret=STRONG, database_url="postgresql://u@h/db")
    assert settings.jwt_secret == STRONG


def test_stale_env_keys_are_ignored():
    # AUTH_DISABLED was removed; an old .env that still sets it must not crash.
    assert _settings(auth_disabled=True).environment == "development"


def test_unknown_environment_is_rejected():
    with pytest.raises(ValidationError, match="ENVIRONMENT"):
        _settings(environment="prod")


def test_production_requires_postgres():
    with pytest.raises(ValidationError, match="Postgres"):
        _settings(environment="production", jwt_secret=STRONG, database_url="sqlite:///x.db")


def test_schema_auto_create_only_in_dev():
    assert _settings(environment="development").should_auto_create_schema
    assert not _settings(
        environment="production", jwt_secret=STRONG, database_url="postgresql://u@h/db"
    ).should_auto_create_schema


def test_cors_defaults_to_no_browser_origins():
    assert _settings().cors_origin_list == []
    assert _settings(cors_origins="https://a.example, https://b.example").cors_origin_list == [
        "https://a.example",
        "https://b.example",
    ]
