import logging

from ai.resilience import CircuitBreaker, TransientError, call_with_retry
from ai.schemas import diagnosis_schema, gemini_response_schema
from utils.config import settings

logger = logging.getLogger(__name__)

_openai_breaker = CircuitBreaker(
    threshold=settings.llm_breaker_threshold,
    cooldown_s=settings.llm_breaker_cooldown_s,
)
_gemini_breaker = CircuitBreaker(
    threshold=settings.llm_breaker_threshold,
    cooldown_s=settings.llm_breaker_cooldown_s,
)

_DIAGNOSIS_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "diagnosis",
        "strict": True,
        "schema": diagnosis_schema(),
    },
}


# Models that answered "Unrecognized request argument: reasoning_effort" (e.g.
# gpt-4o-mini, older fine-tunes). Requests to them leave it out from then on.
_models_without_reasoning: set[str] = set()


def get_llm_client():
    """Returns a thin wrapper exposing .explain() / .chat() regardless of which
    provider (OpenAI or Gemini) is configured."""
    if settings.llm_provider == "gemini":
        return _GeminiClient()
    return _OpenAIClient()


def _openai_sampling(temperature: float) -> dict:
    """Sampling and reasoning arguments for one OpenAI request.

    Reasoning models (the GPT-6 family) reject `temperature` unless reasoning
    effort is "none", and older models reject `reasoning_effort` entirely, so
    each request sends only what the configured model accepts.
    `reasoning_effort` goes through `extra_body` so the pinned SDK does not
    need an upgrade to send it.
    """
    effort = (settings.openai_reasoning_effort or "").strip().lower()
    if not effort or settings.openai_model in _models_without_reasoning:
        return {"temperature": temperature}
    kwargs: dict = {"extra_body": {"reasoning_effort": effort}}
    if effort == "none":
        kwargs["temperature"] = temperature
    return kwargs


class _OpenAIClient:
    def __init__(self):
        from openai import OpenAI
        # max_retries=0: call_with_retry owns the retry loop, so backoff is
        # applied once instead of being multiplied by the SDK's own retries.
        self.client = OpenAI(
            api_key=settings.openai_api_key,
            timeout=settings.llm_timeout_s,
            max_retries=0,
        )

    def explain(self, prompt: str, system_prompt: str) -> str:
        return call_with_retry(
            lambda: self._explain_once(prompt, system_prompt),
            breaker=_openai_breaker,
            label=f"openai({settings.openai_model}).explain",
        )

    def _explain_once(self, prompt: str, system_prompt: str) -> str:
        """Constrains the response to the Diagnosis schema so the model cannot
        return prose or invent fields. Falls back to a plain call for models
        that reject json_schema (e.g. an older fine-tune); the service layer
        still validates the parsed result either way."""
        from openai import (
            APIConnectionError,
            APITimeoutError,
            BadRequestError,
            InternalServerError,
            RateLimitError,
        )

        transient = (APIConnectionError, APITimeoutError, InternalServerError, RateLimitError)
        request = {
            "model": settings.openai_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ],
            **_openai_sampling(0.3),
        }

        try:
            try:
                return self._complete(request, structured=True)
            except BadRequestError as exc:
                message = str(exc).lower()
                if "response_format" not in message and "json_schema" not in message:
                    raise
                logger.warning(
                    "Model %s rejected structured output; retrying without it. %s",
                    settings.openai_model,
                    exc,
                )
                return self._complete(request, structured=False)
        except transient as exc:
            raise TransientError(str(exc)) from exc

    def _complete(self, request: dict, *, structured: bool) -> str:
        kwargs = dict(request)
        if structured:
            kwargs["response_format"] = _DIAGNOSIS_RESPONSE_FORMAT
        response = self._create(**kwargs)
        return response.choices[0].message.content

    def _create(self, **kwargs):
        """One completion request. A model that rejects ``reasoning_effort``
        is retried once without it and remembered, so a configured model like
        gpt-4o-mini still answers instead of failing every request."""
        from openai import BadRequestError

        try:
            return self.client.chat.completions.create(**kwargs)
        except BadRequestError as exc:
            extra = dict(kwargs.get("extra_body") or {})
            if "reasoning_effort" not in str(exc) or "reasoning_effort" not in extra:
                raise
            logger.warning(
                "Model %s rejects reasoning_effort; sending requests without it.", kwargs.get("model")
            )
            _models_without_reasoning.add(kwargs.get("model"))
            extra.pop("reasoning_effort")
            retry = {key: value for key, value in kwargs.items() if key != "extra_body"}
            if extra:
                retry["extra_body"] = extra
            retry.setdefault("temperature", 0.3)
            return self.client.chat.completions.create(**retry)

    def chat(self, messages: list[dict], system_prompt: str) -> str:
        return call_with_retry(
            lambda: self._chat_once(messages, system_prompt),
            breaker=_openai_breaker,
            label=f"openai({settings.openai_model}).chat",
        )

    def _chat_once(self, messages: list[dict], system_prompt: str) -> str:
        from openai import (
            APIConnectionError,
            APITimeoutError,
            InternalServerError,
            RateLimitError,
        )

        try:
            response = self._create(
                model=settings.openai_model,
                messages=[{"role": "system", "content": system_prompt}, *messages],
                **_openai_sampling(0.7),
            )
        except (APIConnectionError, APITimeoutError, InternalServerError, RateLimitError) as exc:
            raise TransientError(str(exc)) from exc
        return response.choices[0].message.content


class _GeminiClient:
    def __init__(self):
        import google.generativeai as genai
        genai.configure(api_key=settings.gemini_api_key)
        self.model = genai.GenerativeModel(settings.gemini_model)

    def explain(self, prompt: str, system_prompt: str) -> str:
        return call_with_retry(
            lambda: self._explain_once(prompt, system_prompt),
            breaker=_gemini_breaker,
            label=f"gemini({settings.gemini_model}).explain",
        )

    def _explain_once(self, prompt: str, system_prompt: str) -> str:
        from google.api_core import exceptions as gexc

        transient = (gexc.ResourceExhausted, gexc.ServiceUnavailable, gexc.DeadlineExceeded, gexc.InternalServerError)
        try:
            response = self.model.generate_content(
                f"{system_prompt}\n\n{prompt}",
                generation_config={
                    "response_mime_type": "application/json",
                    "response_schema": gemini_response_schema(),
                },
                request_options={"timeout": settings.llm_timeout_s},
            )
        except transient as exc:
            raise TransientError(str(exc)) from exc
        return response.text

    def chat(self, messages: list[dict], system_prompt: str) -> str:
        return call_with_retry(
            lambda: self._chat_once(messages, system_prompt),
            breaker=_gemini_breaker,
            label=f"gemini({settings.gemini_model}).chat",
        )

    def _chat_once(self, messages: list[dict], system_prompt: str) -> str:
        from google.api_core import exceptions as gexc

        transient = (gexc.ResourceExhausted, gexc.ServiceUnavailable, gexc.DeadlineExceeded, gexc.InternalServerError)
        history = []
        first_user = True
        for m in messages:
            role = "model" if m["role"] == "assistant" else "user"
            content = m["content"]
            if role == "user" and first_user:
                content = f"{system_prompt}\n\n{content}"
                first_user = False
            history.append({"role": role, "parts": [content]})
        last = history.pop()

        try:
            chat = self.model.start_chat(history=history)
            response = chat.send_message(
                last["parts"][0],
                request_options={"timeout": settings.llm_timeout_s},
            )
        except transient as exc:
            raise TransientError(str(exc)) from exc
        return response.text
