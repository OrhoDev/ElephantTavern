"""429 handling: Groq's token bucket refills in milliseconds, so throttled
calls must be retried rather than dropped."""

import requests

from engine.engine_groq import (
    MAX_RATE_LIMIT_WAIT,
    _is_retriable_response,
    _parse_duration,
    _rate_limit_detail,
    _wait_before_retry,
    rate_limit_delay,
)


TPD_EXHAUSTED = (
    "Rate limit reached for model `llama-3.3-70b-versatile` in organization `org_x` "
    "service tier `on_demand` on tokens per day (TPD): Limit 100000, Used 99367, "
    "Requested 1868. Please try again in 17m47.04s."
)
OVERSIZED = (
    "Request too large for model `llama-3.3-70b-versatile` on tokens per minute (TPM): "
    "Limit 12000, Requested 13500."
)
# A daily-quota 429 leaves the per-minute buckets untouched.
FULL_BUCKET_HEADERS = {
    "x-ratelimit-remaining-tokens": "12000",
    "x-ratelimit-limit-tokens": "12000",
    "x-ratelimit-reset-tokens": "1ms",
}


class _Response:
    def __init__(self, status_code=429, headers=None, body=None):
        self.status_code = status_code
        self.headers = headers or {}
        self._body = body

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


class _Outcome:
    failed = False

    def __init__(self, result):
        self._result = result

    def result(self):
        return self._result


class _RetryState:
    def __init__(self, result, attempt=1):
        self.outcome = _Outcome(result)
        self.attempt_number = attempt


def test_parses_the_duration_formats_groq_actually_returns():
    assert _parse_duration("1ms") == 0.001
    assert _parse_duration("370ms") == 0.37
    assert _parse_duration("6s") == 6.0
    assert _parse_duration("2.5s") == 2.5
    assert _parse_duration("1m30s") == 90.0
    assert _parse_duration("") is None
    assert _parse_duration(None) is None


def test_retry_after_header_wins_over_reset_windows():
    resp = _Response(headers={"retry-after": "5", "x-ratelimit-reset-tokens": "1ms"})
    assert rate_limit_delay(resp) == 5.0


def test_delay_takes_the_longer_of_the_two_reset_windows():
    resp = _Response(
        headers={"x-ratelimit-reset-tokens": "1ms", "x-ratelimit-reset-requests": "6s"}
    )
    assert rate_limit_delay(resp) == 6.0


def test_short_throttle_is_retriable():
    resp = _Response(headers={"x-ratelimit-reset-tokens": "370ms"})
    assert _is_retriable_response(resp) is True


def test_throttle_longer_than_the_cap_is_not_retried():
    resp = _Response(headers={"x-ratelimit-reset-tokens": "2h"})
    assert _is_retriable_response(resp) is False


def test_429_without_headers_is_not_retried_blindly():
    assert _is_retriable_response(_Response(headers={})) is False


def test_server_errors_stay_retriable_and_success_does_not():
    assert _is_retriable_response(_Response(status_code=503)) is True
    assert _is_retriable_response(_Response(status_code=200)) is False
    assert _is_retriable_response(None) is False


def test_wait_honours_the_advertised_reset_window():
    resp = _Response(headers={"x-ratelimit-reset-tokens": "370ms"})
    wait = _wait_before_retry(_RetryState(resp))
    assert 0.37 <= wait <= 1.0


def test_wait_is_capped():
    resp = _Response(headers={"retry-after": "9999"})
    assert _wait_before_retry(_RetryState(resp)) == MAX_RATE_LIMIT_WAIT


def test_daily_quota_is_not_mistaken_for_a_1ms_hiccup():
    """The per-minute headers read full, so only the body reveals the real window."""
    resp = _Response(
        headers=FULL_BUCKET_HEADERS,
        body={"error": {"message": TPD_EXHAUSTED}},
    )
    assert rate_limit_delay(resp) == 1067.04
    assert _is_retriable_response(resp) is False


def test_oversized_request_is_never_retried():
    resp = _Response(
        headers=FULL_BUCKET_HEADERS,
        body={"error": {"message": OVERSIZED}},
    )
    from engine.engine_groq import is_oversized_request

    assert is_oversized_request(resp) is True
    assert _is_retriable_response(resp) is False


def test_detail_includes_the_api_explanation():
    resp = _Response(
        headers=FULL_BUCKET_HEADERS,
        body={"error": {"message": TPD_EXHAUSTED}},
    )
    detail = _rate_limit_detail(resp)
    assert "tokens per day" in detail
    assert "12000/12000 left" in detail


def test_detail_names_the_exhausted_quota():
    resp = _Response(
        headers={
            "x-ratelimit-remaining-tokens": "0",
            "x-ratelimit-limit-tokens": "6000",
            "x-ratelimit-reset-tokens": "1ms",
        }
    )
    detail = _rate_limit_detail(resp)
    assert "tokens: 0/6000 left" in detail
    assert "1ms" in detail


def test_throttled_request_is_retried_then_succeeds(monkeypatch):
    from engine import engine_groq

    calls = []
    throttled = _Response(headers={"x-ratelimit-reset-tokens": "1ms"})
    ok = _Response(status_code=200)

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append(1)
        return throttled if len(calls) == 1 else ok

    monkeypatch.setattr(requests, "post", fake_post)
    monkeypatch.setattr(engine_groq.requests, "post", fake_post)

    result = engine_groq._do_ask_request("http://x", {}, {})
    assert result.status_code == 200
    assert len(calls) == 2


def test_ask_error_json_with_nb_hyphen_is_not_system_error(monkeypatch):
    from engine import engine_groq

    class _Err:
        status_code = 500

        def json(self):
            return {"error": {"message": "ash\u2011light"}}

    monkeypatch.setattr(engine_groq, "_do_ask_request", lambda *_a, **_k: _Err())
    content, _p, _c, _s = engine_groq.ask("hi", api_key="gsk_test")
    assert content.startswith("API Error:")
    assert not content.startswith("System Error:")


def test_daily_quota_cooldown_honors_try_again_window():
    from engine.llm_router.cooldowns import cooldown_seconds_from_error

    seconds = cooldown_seconds_from_error(
        "Rate limit reached for model `openai/gpt-oss-20b` on requests per day (RPD): "
        "Limit 100, Used 100, Requested 1. Please try again in 14m24s."
    )
    assert seconds >= 14 * 60
    assert seconds < 15 * 60


def test_ask_unexpected_exception_is_api_error_not_system_error(monkeypatch):
    from engine import engine_groq

    def boom(*_a, **_k):
        raise RuntimeError("boom")

    monkeypatch.setattr(engine_groq, "_do_ask_request", boom)
    content, _p, _c, _s = engine_groq.ask("hi", api_key="gsk_test")
    assert content.startswith("API Error:")
    assert not content.startswith("System Error:")
