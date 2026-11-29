"""The one place the pipeline talks to a chat model.

Classify and verify both go through OpenRouter, an OpenAI-compatible
gateway in front of many model vendors. Swapping the model a stage uses is
then a model-id change ("openai/gpt-5.4-mini" to some other vendor's
model), not a new SDK. Embeddings (src/embeddings/client.py) use the
same client, so one OpenRouter key pays for everything.

Every call returns an LLMUsage record carrying the exact dollar cost
OpenRouter reports for that generation, so cost is measured rather than
estimated from a price table that goes stale.
"""

from __future__ import annotations

import os
import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import openai
from openai import OpenAI
from pydantic import BaseModel
from tenacity import RetryCallState, retry, retry_if_exception, stop_after_attempt

from ..observability import get_logger, log_event

logger = get_logger(__name__)

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"


@dataclass(frozen=True)
class LLMUsage:
    """One chat call, successful or not. Token and cost fields are None
    when the provider didn't report them (or the call never got a response),
    never guessed."""

    stage: str
    item_key: str | None
    model: str
    provider: str | None
    input_tokens: int | None
    output_tokens: int | None
    reasoning_tokens: int | None
    cached_tokens: int | None
    cost_usd: float | None
    latency_ms: float
    succeeded: bool
    generation_id: str | None = None
    error: str | None = None


UsageSink = Callable[[LLMUsage], None]


@dataclass(frozen=True)
class StructuredResult[T: BaseModel]:
    parsed: T | None
    usage: LLMUsage


def get_client() -> OpenAI:
    api_key = os.environ.get("OPENROUTER_API_KEY")
    if not api_key:
        raise RuntimeError(
            "OPENROUTER_API_KEY is required for classify/verify calls. "
            "Create a key at https://openrouter.ai/keys and add it to .env."
        )
    # max_retries=0: retries are handled once, below, by one policy that
    # knows about OpenRouter's per-minute limits. The SDK's own default of 2
    # quick retries would multiply with ours.
    return OpenAI(base_url=OPENROUTER_BASE_URL, api_key=api_key, max_retries=0)


def is_retryable(exc: BaseException) -> bool:
    """Rate limits, server errors, network blips and truncated or malformed
    JSON are worth another attempt. Other 4xx responses (bad request, bad
    key, out of credits, unknown model) fail identically every time, so
    retrying them only adds latency."""
    if isinstance(exc, openai.APIStatusError):
        return exc.status_code == 429 or exc.status_code >= 500
    return True


# A rate-limited call needs enough attempts to outlast a one-minute window.
MAX_ATTEMPTS = 6
_RATE_LIMIT_BASE_SECONDS = 5.0
_RATE_LIMIT_CAP_SECONDS = 60.0
_JITTER_SECONDS = 5.0


def retry_wait_seconds(retry_state: RetryCallState) -> float:
    """How long to wait before the next attempt.

    A 429 waits for the rate-limit window: Retry-After when the response
    sends it, otherwise 5s, 10s, 20s, 40s, then 60s, plus jitter so
    concurrent workers don't all retry in the same instant. Found the hard
    way: OpenRouter limits new accounts to 20 requests/minute per model, and
    the old 0.5-4s backoff retried inside the same window, so half an eval
    run's classify calls failed. Everything else (5xx, malformed JSON) keeps
    the short backoff.
    """
    exc = retry_state.outcome.exception() if retry_state.outcome else None
    attempt = retry_state.attempt_number
    if isinstance(exc, openai.APIStatusError) and exc.status_code == 429:
        retry_after = exc.response.headers.get("retry-after")
        try:
            base = float(retry_after) if retry_after else None
        except ValueError:
            base = None
        if base is None:
            base = min(_RATE_LIMIT_CAP_SECONDS, _RATE_LIMIT_BASE_SECONDS * 2 ** (attempt - 1))
        return base + random.uniform(0, _JITTER_SECONDS)
    return min(4.0, 0.5 * 2 ** (attempt - 1))


@retry(
    retry=retry_if_exception(is_retryable),
    stop=stop_after_attempt(MAX_ATTEMPTS),
    wait=retry_wait_seconds,
    reraise=True,
)
def _parse_with_retry(client: OpenAI, **kwargs: Any):
    return client.chat.completions.parse(**kwargs)


@retry(
    retry=retry_if_exception(is_retryable),
    stop=stop_after_attempt(MAX_ATTEMPTS),
    wait=retry_wait_seconds,
    reraise=True,
)
def embed_with_retry(client: OpenAI, **kwargs: Any):
    """Same retry policy as the chat calls, for embeddings: the client has
    the SDK's own retries off, so without this one 429 would end a run."""
    return client.embeddings.create(**kwargs)


def _get(obj: Any, *path: str) -> Any:
    for name in path:
        if obj is None:
            return None
        obj = getattr(obj, name, None)
    return obj


def _describe(exc: BaseException) -> str:
    if isinstance(exc, openai.APIStatusError):
        return f"{type(exc).__name__}:{exc.status_code}"
    return type(exc).__name__


def structured_completion[T: BaseModel](
    client: OpenAI,
    *,
    model: str,
    system: str,
    user: str,
    schema: type[T],
    reasoning_effort: str,
    max_tokens: int,
    stage: str,
    item_key: str | None = None,
) -> StructuredResult[T]:
    """Calls the model with a JSON-schema response format and returns the
    parsed object (None on refusal or failure) plus a usage record.

    Never raises for API or parsing failures. Callers already degrade a
    failed call to "no findings" or "no verification"; doing that here, in
    one place, also guarantees every failure still produces a usage record
    for the cost ledger.
    """
    started = time.perf_counter()
    try:
        response = _parse_with_retry(
            client,
            model=model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            response_format=schema,
            reasoning_effort=reasoning_effort,
            # OpenRouter reserves credit for max_tokens up front. Left unset,
            # that is the model's whole output window (65k tokens for
            # gpt-5.4-mini), which a low balance rejects with a 402 even
            # for a tiny answer.
            max_tokens=max_tokens,
            extra_body={
                # Route only to providers that honor every parameter sent
                # (response_format in particular), never to one that would
                # silently ignore the schema.
                "provider": {"require_parameters": True},
                "usage": {"include": True},
            },
        )
    except Exception as exc:  # noqa: BLE001 -- see docstring
        usage = LLMUsage(
            stage=stage, item_key=item_key, model=model, provider=None,
            input_tokens=None, output_tokens=None, reasoning_tokens=None,
            cached_tokens=None, cost_usd=None,
            latency_ms=(time.perf_counter() - started) * 1000,
            succeeded=False, error=_describe(exc),
        )
        _log(usage)
        return StructuredResult(parsed=None, usage=usage)

    raw_usage = getattr(response, "usage", None)
    cost = _get(raw_usage, "cost")
    usage = LLMUsage(
        stage=stage,
        item_key=item_key,
        model=model,
        provider=getattr(response, "provider", None),
        input_tokens=_get(raw_usage, "prompt_tokens"),
        output_tokens=_get(raw_usage, "completion_tokens"),
        reasoning_tokens=_get(raw_usage, "completion_tokens_details", "reasoning_tokens"),
        cached_tokens=_get(raw_usage, "prompt_tokens_details", "cached_tokens"),
        cost_usd=float(cost) if cost is not None else None,
        latency_ms=(time.perf_counter() - started) * 1000,
        succeeded=True,
        generation_id=getattr(response, "id", None),
    )
    _log(usage)
    return StructuredResult(parsed=response.choices[0].message.parsed, usage=usage)


def _log(usage: LLMUsage) -> None:
    log_event(
        logger,
        "llm_call" if usage.succeeded else "llm_call_failed",
        stage=usage.stage,
        item_key=usage.item_key,
        model=usage.model,
        provider=usage.provider,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        reasoning_tokens=usage.reasoning_tokens,
        cost_usd=usage.cost_usd,
        duration_ms=round(usage.latency_ms, 1),
        error=usage.error,
    )
