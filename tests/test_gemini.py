"""Gemini's API errors become provider-neutral errors the agent can act on (no API calls)."""

from google.genai import errors

from app.llm.base import ModelOverloaded, QuotaExceeded
from app.llm.gemini import translate_error


def api_error(cls, code, status, message):
    return cls(code, {"error": {"code": code, "status": status, "message": message}})


def test_overload_and_timeout_mean_try_again_later():
    for code, status in [(503, "UNAVAILABLE"), (504, "DEADLINE_EXCEEDED")]:
        error = translate_error(api_error(errors.ServerError, code, status, "high demand"))
        assert isinstance(error, ModelOverloaded)


def test_daily_quota_is_told_apart_from_the_per_minute_limit():
    daily = translate_error(api_error(errors.ClientError, 429, "RESOURCE_EXHAUSTED",
                                      "Generate content requests per day limit exceeded on Free Tier."))
    minute = translate_error(api_error(errors.ClientError, 429, "RESOURCE_EXHAUSTED",
                                       "Generate content requests per minute limit exceeded."))
    assert isinstance(daily, QuotaExceeded) and daily.daily
    assert isinstance(minute, QuotaExceeded) and not minute.daily


def test_other_errors_are_left_alone():
    error = api_error(errors.ClientError, 400, "INVALID_ARGUMENT", "bad request")
    assert translate_error(error) is error
