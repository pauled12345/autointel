import json

import pytest
from pydantic import ValidationError

from utils.config import Settings

SERVICE_ACCOUNT = json.dumps({"type": "service_account", "project_id": "autointel-test"})


def _settings(**overrides) -> Settings:
    # _env_file=None keeps the developer's real backend/.env out of the test.
    return Settings(_env_file=None, **overrides)


def test_development_starts_without_firebase_credentials():
    assert _settings(environment="development", firebase_credentials_path="/nope.json")


def test_production_refuses_to_start_without_firebase_credentials():
    with pytest.raises(ValidationError, match="FIREBASE_CREDENTIALS_JSON"):
        _settings(environment="production", firebase_credentials_path="/nope.json")


def test_production_accepts_inline_credentials():
    settings = _settings(environment="production", firebase_credentials_json=SERVICE_ACCOUNT)
    assert settings.firebase_require_verified_email is True


def test_production_accepts_a_credentials_file(tmp_path):
    path = tmp_path / "sa.json"
    path.write_text(SERVICE_ACCOUNT)
    assert _settings(environment="production", firebase_credentials_path=str(path))


def test_production_refuses_auth_bypass():
    with pytest.raises(ValidationError, match="AUTH_DISABLED"):
        _settings(environment="production", firebase_credentials_json=SERVICE_ACCOUNT, auth_disabled=True)


def test_old_jwt_secret_in_env_is_ignored():
    assert _settings(jwt_secret="left-over-from-the-old-login")


def test_cors_defaults_to_no_browser_origins():
    assert _settings().cors_origin_list == []
    assert _settings(cors_origins="https://a.example, https://b.example").cors_origin_list == [
        "https://a.example",
        "https://b.example",
    ]
