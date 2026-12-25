"""Request shape sent to OpenAI for the configured model.

gpt-4o-mini stops working in the API on 2027-01-14. Its replacement,
gpt-6-luna, is a reasoning model: it rejects `temperature` unless reasoning
effort is "none", and older models reject `reasoning_effort` altogether.
"""
import json
from types import SimpleNamespace

import pytest

from ai import llm_client
from utils.config import Settings, settings


class FakeCompletions:
    def __init__(self):
        self.requests = []

    def create(self, **kwargs):
        self.requests.append(kwargs)
        message = SimpleNamespace(content=json.dumps({"ok": True}))
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


@pytest.fixture
def fake(monkeypatch):
    completions = FakeCompletions()
    client = llm_client._OpenAIClient.__new__(llm_client._OpenAIClient)
    client.client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    return client, completions


def test_default_model_is_not_one_that_retires():
    retiring = {"gpt-4o", "gpt-4o-mini", "gpt-4.1", "gpt-4.1-mini"}
    default = Settings.model_fields["openai_model"].default
    assert default == "gpt-6-luna"
    assert default not in retiring
    assert Settings.model_fields["openai_reasoning_effort"].default == "none"


def test_effort_none_sends_effort_and_keeps_temperature(fake, monkeypatch):
    monkeypatch.setattr(settings, "openai_model", "gpt-6-luna")
    monkeypatch.setattr(settings, "openai_reasoning_effort", "none")
    client, completions = fake

    client.explain("prompt", "system")
    client.chat([{"role": "user", "content": "hi"}], "system")

    explain, chat = completions.requests
    assert explain["model"] == "gpt-6-luna"
    assert explain["extra_body"] == {"reasoning_effort": "none"}
    assert explain["temperature"] == 0.3
    assert explain["response_format"]["json_schema"]["strict"] is True
    assert chat["extra_body"] == {"reasoning_effort": "none"}
    assert chat["temperature"] == 0.7


def test_higher_effort_drops_temperature(fake, monkeypatch):
    monkeypatch.setattr(settings, "openai_reasoning_effort", "Low")
    client, completions = fake

    client.explain("prompt", "system")
    client.chat([{"role": "user", "content": "hi"}], "system")

    for request in completions.requests:
        assert request["extra_body"] == {"reasoning_effort": "low"}
        assert "temperature" not in request


def test_empty_effort_keeps_the_old_request_for_older_models(fake, monkeypatch):
    monkeypatch.setattr(settings, "openai_model", "ft:gpt-4o-mini-custom")
    monkeypatch.setattr(settings, "openai_reasoning_effort", "")
    client, completions = fake

    client.explain("prompt", "system")

    (request,) = completions.requests
    assert request["temperature"] == 0.3
    assert "extra_body" not in request
    assert "reasoning_effort" not in request


def test_openai_sdk_accepts_extra_body():
    # The pinned SDK predates `reasoning_effort`, so it must reach the API
    # through extra_body rather than as a keyword argument.
    from openai.resources.chat.completions import Completions
    import inspect

    assert "extra_body" in inspect.signature(Completions.create).parameters


class RejectsReasoning(FakeCompletions):
    """Like gpt-4o-mini: 400 on reasoning_effort."""

    def create(self, **kwargs):
        if "reasoning_effort" in (kwargs.get("extra_body") or {}):
            import httpx
            from openai import BadRequestError

            request = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")
            raise BadRequestError(
                "Error code: 400 - Unrecognized request argument supplied: reasoning_effort",
                response=httpx.Response(400, request=request),
                body=None,
            )
        return super().create(**kwargs)


def test_a_model_that_rejects_reasoning_effort_still_answers(monkeypatch):
    monkeypatch.setattr(settings, "openai_model", "gpt-4o-mini")
    monkeypatch.setattr(settings, "openai_reasoning_effort", "none")
    monkeypatch.setattr(llm_client, "_models_without_reasoning", set())
    completions = RejectsReasoning()
    client = llm_client._OpenAIClient.__new__(llm_client._OpenAIClient)
    client.client = SimpleNamespace(chat=SimpleNamespace(completions=completions))

    assert client.chat([{"role": "user", "content": "hi"}], "be brief") == json.dumps({"ok": True})
    assert "extra_body" not in completions.requests[-1]
    assert completions.requests[-1]["temperature"] == 0.7

    # Remembered: the next request goes out without it the first time.
    client.explain("P0171", "system")
    assert all("extra_body" not in r for r in completions.requests)
