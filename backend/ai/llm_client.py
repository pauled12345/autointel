"""Provider clients behind one contract (:class:`LLMClient`).

Both providers: translate their SDK's retryable failures into
:class:`TransientError` (everything else propagates and the service layer
degrades to a fallback), cap output size, and log token usage per call so
cost per diagnosis is visible in the logs.
"""

import logging
from typing import Protocol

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

# A diagnosis is ~300-600 tokens; the cap stops a runaway generation from
# costing more than a normal answer by an order of magnitude.
MAX_DIAGNOSIS_TOKENS = 1200
MAX_CHAT_TOKENS = 800


class LLMClient(Protocol):
    def explain(self, prompt: str, system_prompt: str) -> str:
        """Returns the raw JSON text of a Diagnosis."""

    def chat(self, messages: list[dict], system_prompt: str) -> str:
        """Returns the assistant's reply text."""


def _log_usage(provider: str, model: str, operation: str, prompt_tokens, completion_tokens) -> None:
    logger.info(
        "llm usage",
        extra={
            "gen_ai.system": provider,
            "gen_ai.request.model": model,
            "gen_ai.operation.name": operation,
            "gen_ai.usage.input_tokens": prompt_tokens,
            "gen_ai.usage.output_tokens": completion_tokens,
        },
    )


_DIAGNOSIS_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "diagnosis",
        "strict": True,
        "schema": diagnosis_schema(),
    },
}


def get_llm_client() -> LLMClient:
    """Returns a thin wrapper exposing .explain() / .chat() regardless of which
    provider (OpenAI or Gemini) is configured."""
    if settings.llm_provider == "gemini":
        return _GeminiClient()
    return _OpenAIClient()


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
            "temperature": 0.3,
            "max_tokens": MAX_DIAGNOSIS_TOKENS,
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
        response = self.client.chat.completions.create(**kwargs)
        self._log(response, "explain")
        return response.choices[0].message.content

    @staticmethod
    def _log(response, operation: str) -> None:
        usage = getattr(response, "usage", None)
        _log_usage(
            "openai",
            settings.openai_model,
            operation,
            getattr(usage, "prompt_tokens", None),
            getattr(usage, "completion_tokens", None),
        )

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
            response = self.client.chat.completions.create(
                model=settings.openai_model,
                messages=[{"role": "system", "content": system_prompt}, *messages],
                temperature=0.7,
                max_tokens=MAX_CHAT_TOKENS,
            )
        except (APIConnectionError, APITimeoutError, InternalServerError, RateLimitError) as exc:
            raise TransientError(str(exc)) from exc
        self._log(response, "chat")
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
                    "max_output_tokens": MAX_DIAGNOSIS_TOKENS,
                },
                request_options={"timeout": settings.llm_timeout_s},
            )
        except transient as exc:
            raise TransientError(str(exc)) from exc
        self._log(response, "explain")
        return response.text

    @staticmethod
    def _log(response, operation: str) -> None:
        usage = getattr(response, "usage_metadata", None)
        _log_usage(
            "gemini",
            settings.gemini_model,
            operation,
            getattr(usage, "prompt_token_count", None),
            getattr(usage, "candidates_token_count", None),
        )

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
                generation_config={"max_output_tokens": MAX_CHAT_TOKENS},
                request_options={"timeout": settings.llm_timeout_s},
            )
        except transient as exc:
            raise TransientError(str(exc)) from exc
        self._log(response, "chat")
        return response.text
