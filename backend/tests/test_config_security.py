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
        _settings(environment="production", jwt_secret=secret)


def test_production_accepts_a_strong_secret():
    assert _settings(environment="production", jwt_secret=STRONG).jwt_secret == STRONG


def test_production_refuses_auth_bypass():
    with pytest.raises(ValidationError, match="AUTH_DISABLED"):
        _settings(environment="production", jwt_secret=STRONG, auth_disabled=True)


def test_cors_defaults_to_no_browser_origins():
    assert _settings().cors_origin_list == []
    assert _settings(cors_origins="https://a.example, https://b.example").cors_origin_list == [
        "https://a.example",
        "https://b.example",
    ]
