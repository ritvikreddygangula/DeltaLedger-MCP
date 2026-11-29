import tiktoken

from src.embeddings.client import MAX_INPUT_TOKENS, get_embeddings


class _StubEmbeddingData:
    def __init__(self, embedding, index):
        self.embedding = embedding
        self.index = index


class _StubEmbeddingResponse:
    def __init__(self, data):
        self.data = data


class _StubEmbeddings:
    def __init__(self, vectors_by_input):
        self._vectors_by_input = vectors_by_input
        self.calls = []

    def create(self, model, input):
        self.calls.append({"model": model, "input": input})
        data = [
            _StubEmbeddingData(self._vectors_by_input[text], i)
            for i, text in enumerate(input)
        ]
        return _StubEmbeddingResponse(data)


class _StubEmbeddingClient:
    def __init__(self, vectors_by_input):
        self.embeddings = _StubEmbeddings(vectors_by_input)


class _RecordingEmbeddings:
    """Records whatever input text is actually sent, without needing to know
    it in advance -- used to test truncation, where the exact truncated
    string isn't known ahead of time."""

    def __init__(self):
        self.calls = []

    def create(self, model, input):
        self.calls.append({"model": model, "input": input})
        data = [_StubEmbeddingData([0.0], i) for i in range(len(input))]
        return _StubEmbeddingResponse(data)


class _RecordingClient:
    def __init__(self):
        self.embeddings = _RecordingEmbeddings()


def test_get_embeddings_returns_vectors_in_input_order():
    client = _StubEmbeddingClient(
        vectors_by_input={"hello": [0.1, 0.2], "world": [0.3, 0.4]}
    )

    vectors = get_embeddings(["hello", "world"], client=client)

    assert vectors == [[0.1, 0.2], [0.3, 0.4]]


def test_get_embeddings_sends_correct_model_and_input():
    client = _StubEmbeddingClient(vectors_by_input={"hello": [0.1, 0.2]})

    get_embeddings(["hello"], client=client)

    call = client.embeddings.calls[0]
    # OpenAI's model, served through OpenRouter (same vectors, one API key).
    assert call["model"] == "openai/text-embedding-3-small"
    assert call["input"] == ["hello"]


def test_get_embeddings_reorders_by_response_index():
    # Simulate a response returning results out of input order -- the
    # function should still return vectors matching the ORIGINAL input order.
    client = _StubEmbeddingClient(vectors_by_input={"a": [1.0], "b": [2.0]})
    out_of_order_data = [
        _StubEmbeddingData([2.0], index=1),
        _StubEmbeddingData([1.0], index=0),
    ]
    client.embeddings.create = lambda model, input: _StubEmbeddingResponse(
        out_of_order_data
    )

    vectors = get_embeddings(["a", "b"], client=client)

    assert vectors == [[1.0], [2.0]]


def test_long_text_is_truncated_to_token_limit():
    encoding = tiktoken.encoding_for_model("text-embedding-3-small")
    long_text = "risk factor sentence. " * 5000  # comfortably over 8192 tokens
    client = _RecordingClient()

    get_embeddings([long_text], client=client)

    sent_text = client.embeddings.calls[0]["input"][0]
    assert len(encoding.encode(sent_text)) <= MAX_INPUT_TOKENS
    assert len(sent_text) < len(long_text)


def test_short_text_is_not_truncated():
    client = _RecordingClient()

    get_embeddings(["short text"], client=client)

    assert client.embeddings.calls[0]["input"][0] == "short text"


def test_default_client_is_the_openrouter_client(monkeypatch):
    import src.embeddings.client as module

    stub = _StubEmbeddingClient(vectors_by_input={"hello": [0.5]})
    monkeypatch.setattr(module, "get_client", lambda: stub)

    assert get_embeddings(["hello"]) == [[0.5]]


class _UsageEmbeddings:
    """Mimics OpenRouter's embeddings response: it reports the served model
    without the "openai/" prefix, plus token usage and exact cost."""

    def __init__(self, raises=None):
        self._raises = raises

    def create(self, model, input):
        if self._raises:
            raise self._raises
        response = _StubEmbeddingResponse([_StubEmbeddingData([0.1], i) for i in range(len(input))])
        response.model = "text-embedding-3-small"
        response.provider = "OpenAI"
        response.id = "gen-emb"
        response.usage = type("U", (), {"prompt_tokens": 9, "cost": 1.8e-07})()
        return response


class _UsageClient:
    def __init__(self, raises=None):
        self.embeddings = _UsageEmbeddings(raises)


def test_reports_one_usage_record_per_embedding_call():
    seen = []

    get_embeddings(["a", "b"], client=_UsageClient(), on_usage=seen.append)

    assert len(seen) == 1
    usage = seen[0]
    assert usage.stage == "embed"
    assert usage.model == "text-embedding-3-small"
    assert usage.provider == "OpenAI"
    assert usage.input_tokens == 9
    assert usage.output_tokens is None  # embeddings produce no output tokens
    assert usage.cost_usd == 1.8e-07
    assert usage.succeeded is True
    assert usage.generation_id == "gen-emb"


def test_failed_embedding_call_is_recorded_and_still_raises():
    import pytest

    seen = []

    with pytest.raises(RuntimeError, match="boom"):
        get_embeddings(["a"], client=_UsageClient(raises=RuntimeError("boom")), on_usage=seen.append)

    assert [(u.stage, u.succeeded, u.error, u.model) for u in seen] == [
        ("embed", False, "RuntimeError", "text-embedding-3-small"),
    ]


def test_short_texts_never_import_tiktoken():
    # The deployed API embeds short search queries and doesn't install
    # tiktoken, so it must only load for inputs that could exceed the limit.
    import subprocess
    import sys

    code = (
        "import sys\n"
        "from types import SimpleNamespace as NS\n"
        "from src.embeddings.client import get_embeddings\n"
        "stub = NS(embeddings=NS(create=lambda model, input: NS(data=[NS(embedding=[0.1], index=0)])))\n"
        "get_embeddings(['short query'], client=stub)\n"
        "print('tiktoken' in sys.modules)\n"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"


def test_rate_limited_embedding_call_is_retried():
    # build_chunks makes ~55 embedding calls on a rate-limited account; the
    # client has SDK retries off, so get_embeddings must retry 429s itself.
    import httpx
    import openai

    request = httpx.Request("POST", "https://openrouter.ai/api/v1/embeddings")
    rate_limited = openai.APIStatusError("rate limited", response=httpx.Response(429, request=request), body=None)
    attempts = []

    def create(model, input):
        attempts.append(1)
        if len(attempts) < 3:
            raise rate_limited
        return _StubEmbeddingResponse([_StubEmbeddingData([0.5], 0)])

    client = type("C", (), {"embeddings": type("E", (), {"create": staticmethod(create)})()})()

    assert get_embeddings(["hello"], client=client) == [[0.5]]
    assert len(attempts) == 3
