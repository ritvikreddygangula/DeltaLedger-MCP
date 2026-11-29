import time

from openai import OpenAI

from ..llm.client import LLMUsage, UsageSink, _describe, embed_with_retry, get_client

# OpenAI's text-embedding-3-small, served through OpenRouter: the same model
# and the same 1536-dim vectors as calling OpenAI directly, but billed to the
# one OpenRouter key the chat calls already use.
DEFAULT_MODEL = "openai/text-embedding-3-small"

# OpenAI's stated limit is 8192 tokens per embedding input; stay one under
# as a safety margin rather than sitting exactly on the boundary.
MAX_INPUT_TOKENS = 8191


def _truncate_to_token_limit(text: str, model: str) -> str:
    # A token is at least one character, so text this short can't exceed the
    # limit. Skipping tiktoken here keeps it out of the deployed API, which
    # embeds short search queries and doesn't install it.
    if len(text) <= MAX_INPUT_TOKENS:
        return text
    import tiktoken

    try:
        # tiktoken knows "text-embedding-3-small", not OpenRouter's
        # "openai/"-prefixed id.
        encoding = tiktoken.encoding_for_model(model.removeprefix("openai/"))
    except KeyError:
        encoding = tiktoken.get_encoding("cl100k_base")
    tokens = encoding.encode(text)
    if len(tokens) <= MAX_INPUT_TOKENS:
        return text
    return encoding.decode(tokens[:MAX_INPUT_TOKENS])


def get_embeddings(
    texts: list[str],
    client: OpenAI | None = None,
    model: str = DEFAULT_MODEL,
    on_usage: UsageSink | None = None,
    retry: bool = True,
) -> list[list[float]]:
    """Section bodies (e.g. a full Risk Factors section) can easily exceed
    the embedding model's 8192-token input limit, so each text is truncated
    to a safe token count before being sent -- losing the tail of very long
    sections is an acceptable trade-off for this similarity-preview pipeline,
    not for the LLM-based classifier agents (a later Part), which will read
    full section text directly rather than through an embedding.

    on_usage, when given, receives one LLMUsage record (stage "embed") per
    call, the same record the chat stages produce, so embedding spend shows
    up in the llm_calls ledger next to classify and verify. Unlike the chat
    stages, a failure here still raises: alignment can't proceed without
    vectors.
    """
    client = client or get_client()
    truncated = [_truncate_to_token_limit(t, model) for t in texts]
    started = time.perf_counter()
    try:
        # Batch jobs ride out rate limits; a live request (retry=False) should
        # fail fast and let the caller fall back instead.
        create = embed_with_retry if retry else (lambda c, **kw: c.embeddings.create(**kw))
        response = create(client, model=model, input=truncated)
    except Exception as exc:
        if on_usage is not None:
            on_usage(_usage(model, None, started, error=_describe(exc)))
        raise
    if on_usage is not None:
        on_usage(_usage(model, response, started))
    ordered = sorted(response.data, key=lambda item: item.index)
    return [item.embedding for item in ordered]


def _usage(model: str, response, started: float, error: str | None = None) -> LLMUsage:
    raw = getattr(response, "usage", None)
    cost = getattr(raw, "cost", None)
    return LLMUsage(
        stage="embed",
        item_key=None,
        # The model OpenRouter reports serving ("text-embedding-3-small"),
        # falling back to the requested id without its vendor prefix.
        model=getattr(response, "model", None) or model.removeprefix("openai/"),
        provider=getattr(response, "provider", None),
        input_tokens=getattr(raw, "prompt_tokens", None),
        output_tokens=None,
        reasoning_tokens=None,
        cached_tokens=None,
        cost_usd=float(cost) if cost is not None else None,
        latency_ms=(time.perf_counter() - started) * 1000,
        succeeded=error is None,
        generation_id=getattr(response, "id", None),
        error=error,
    )
