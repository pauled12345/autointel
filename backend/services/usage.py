"""Per-user caps on LLM-backed requests, so one account (or a stolen token)
can't run up the provider bill. In-process, like utils/rate_limit.py."""

from utils.config import settings
from utils.rate_limit import SlidingWindowLimiter

_DAY = 24 * 60 * 60

diagnosis_limiter = SlidingWindowLimiter(limit=settings.llm_daily_diagnoses_per_user, window_s=_DAY)
chat_limiter = SlidingWindowLimiter(limit=settings.llm_daily_chats_per_user, window_s=_DAY)


def allow_llm_diagnosis(user_id) -> bool:
    return diagnosis_limiter.check_and_hit(str(user_id)) is None


def chat_retry_after(user_id) -> float | None:
    return chat_limiter.check_and_hit(str(user_id))
