from types import SimpleNamespace

import httpx
import openai
import pytest
from pydantic import BaseModel

from src.llm.client import (
    OPENROUTER_BASE_URL,
    LLMUsage,
    get_client,
    is_retryable,
    structured_completion,
)


class _Answer(BaseModel):
    answer: str


def _usage(**overrides):
    # Shape copied from a real OpenRouter chat.completions response
    # (openai/gpt-5.4-mini, served by OpenAI), trimmed to the fields we read.
    data = {
        "prompt_tokens": 62,
        "completion_tokens": 48,
        "total_tokens": 110,
        "completion_tokens_details": SimpleNamespace(reasoning_tokens=30),
        "prompt_tokens_details": SimpleNamespace(cached_tokens=0),
        "cost": 0.0002625,
    }
    data.update(overrides)
    return SimpleNamespace(**data)


def _response(parsed, usage=None, provider="OpenAI"):
    message = SimpleNamespace(parsed=parsed, refusal=None)
    return SimpleNamespace(
        id="gen-123",
        model="openai/gpt-5.4-mini",
        provider=provider,
        choices=[SimpleNamespace(message=message, finish_reason="stop")],
        usage=usage if usage is not None else _usage(),
    )


class _StubCompletions:
    def __init__(self, outcomes):
        # Each outcome is either a response to return or an exception to raise.
        self._outcomes = list(outcomes)
        self.calls = []

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        outcome = self._outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


def _client(*outcomes):
    completions = _StubCompletions(outcomes)
    return SimpleNamespace(chat=SimpleNamespace(completions=completions)), completions


def _call(client, **overrides):
    kwargs = {
        "model": "openai/gpt-5.4-mini",
        "system": "sys",
        "user": "usr",
        "schema": _Answer,
        "reasoning_effort": "low",
        "max_tokens": 1000,
        "stage": "classify",
        "item_key": "1A",
    }
    kwargs.update(overrides)
    return structured_completion(client, **kwargs)


def _status_error(status: int) -> openai.APIStatusError:
    request = httpx.Request("POST", OPENROUTER_BASE_URL + "/chat/completions")
    return openai.APIStatusError(
        "boom", response=httpx.Response(status, request=request), body=None
    )


def test_returns_parsed_output_and_usage_with_real_cost():
    client, _ = _client(_response(_Answer(answer="hi")))

    result = _call(client)

    assert result.parsed == _Answer(answer="hi")
    usage = result.usage
    assert isinstance(usage, LLMUsage)
    assert (usage.stage, usage.item_key, usage.model, usage.provider) == (
        "classify", "1A", "openai/gpt-5.4-mini", "OpenAI",
    )
    assert (usage.input_tokens, usage.output_tokens) == (62, 48)
    assert (usage.reasoning_tokens, usage.cached_tokens) == (30, 0)
    assert usage.cost_usd == pytest.approx(0.0002625)
    assert usage.succeeded is True
    assert usage.generation_id == "gen-123"
    assert usage.latency_ms >= 0


def test_sends_schema_effort_token_cap_and_provider_routing():
    client, completions = _client(_response(_Answer(answer="hi")))

    _call(client, max_tokens=1234, reasoning_effort="medium")

    call = completions.calls[0]
    assert call["model"] == "openai/gpt-5.4-mini"
    assert call["messages"] == [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "usr"},
    ]
    assert call["response_format"] is _Answer
    assert call["reasoning_effort"] == "medium"
    # Without an explicit cap OpenRouter reserves credit for the model's full
    # output window (65k tokens for gpt-5.4-mini) and rejects the call with
    # 402 on a low balance, even for a tiny answer.
    assert call["max_tokens"] == 1234
    # Only route to providers that honor every parameter we send, so a
    # provider that silently ignores response_format can never be picked.
    assert call["extra_body"]["provider"]["require_parameters"] is True


def test_missing_usage_fields_become_none_not_errors():
    bare_usage = SimpleNamespace(prompt_tokens=10, completion_tokens=5)
    client, _ = _client(_response(_Answer(answer="hi"), usage=bare_usage, provider=None))

    usage = _call(client).usage

    assert (usage.input_tokens, usage.output_tokens) == (10, 5)
    assert usage.reasoning_tokens is None
    assert usage.cached_tokens is None
    assert usage.cost_usd is None
    assert usage.provider is None


def test_retries_transient_errors_then_succeeds():
    client, completions = _client(_status_error(429), _status_error(503), _response(_Answer(answer="ok")))

    result = _call(client)

    assert result.parsed == _Answer(answer="ok")
    assert len(completions.calls) == 3


def test_non_retryable_error_fails_fast_and_reports_a_failed_call():
    client, completions = _client(_status_error(402))  # out of credits

    result = _call(client)

    assert result.parsed is None
    assert len(completions.calls) == 1  # retrying a 402 can only fail again
    assert result.usage.succeeded is False
    assert result.usage.error == "APIStatusError:402"
    assert result.usage.cost_usd is None


def test_exhausted_retries_report_a_failed_call():
    from src.llm.client import MAX_ATTEMPTS

    client, completions = _client(*[_status_error(500)] * MAX_ATTEMPTS)

    result = _call(client)

    assert result.parsed is None
    assert len(completions.calls) == MAX_ATTEMPTS
    assert result.usage.succeeded is False
    assert result.usage.error == "APIStatusError:500"


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (_status_error(429), True),
        (_status_error(500), True),
        (_status_error(400), False),
        (_status_error(401), False),
        (_status_error(402), False),
        (_status_error(404), False),
        (ValueError("Invalid JSON: EOF while parsing"), True),  # truncated output
    ],
)
def test_is_retryable(exc, expected):
    assert is_retryable(exc) is expected


def test_get_client_requires_openrouter_key(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)

    with pytest.raises(RuntimeError, match="OPENROUTER_API_KEY"):
        get_client()


def test_get_client_points_at_openrouter(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")

    client = get_client()

    assert str(client.base_url).rstrip("/") == OPENROUTER_BASE_URL
    assert client.api_key == "sk-or-test"


def _rate_limited(retry_after: str | None = None) -> openai.APIStatusError:
    request = httpx.Request("POST", OPENROUTER_BASE_URL + "/chat/completions")
    headers = {"retry-after": retry_after} if retry_after else {}
    return openai.APIStatusError(
        "rate limited", response=httpx.Response(429, request=request, headers=headers), body=None
    )


def _wait_after(exc, attempt):
    from types import SimpleNamespace as NS

    from src.llm.client import retry_wait_seconds

    outcome = NS(exception=lambda: exc, failed=True)
    return retry_wait_seconds(NS(outcome=outcome, attempt_number=attempt))


def test_rate_limit_waits_for_the_window_not_a_few_seconds():
    # OpenRouter's new-account cap is 20 requests/minute per model: a 0.5-4s
    # backoff retries inside the same window and fails every time.
    waits = [_wait_after(_rate_limited(), n) for n in range(1, 6)]

    assert waits[0] >= 5
    assert waits == sorted(waits)
    assert max(waits) <= 60 + 5  # capped, plus jitter


def test_rate_limit_honors_retry_after_header():
    assert 30 <= _wait_after(_rate_limited(retry_after="30"), 1) <= 35


def test_other_retryable_errors_keep_a_short_backoff():
    assert _wait_after(_status_error(503), 1) <= 4
    assert _wait_after(ValueError("bad json"), 3) <= 4


def test_rate_limited_call_gets_enough_attempts_to_outlast_a_window():
    from src.llm.client import MAX_ATTEMPTS

    client, completions = _client(*[_rate_limited()] * (MAX_ATTEMPTS - 1), _response(_Answer(answer="ok")))

    assert _call(client).parsed == _Answer(answer="ok")
    assert len(completions.calls) == MAX_ATTEMPTS


def test_sdk_retries_are_off_so_only_one_policy_retries(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")

    assert get_client().max_retries == 0
