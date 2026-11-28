"""Test doubles for the OpenRouter chat client (src/llm/client.py).

They mimic only the slice of `openai.OpenAI` the pipeline uses,
`client.chat.completions.parse(**kwargs)`, and record each call's kwargs
on `client.calls` so tests can assert on the prompt, model and effort.
"""

from types import SimpleNamespace


def _response(parsed):
    return SimpleNamespace(
        id="gen-test",
        provider="StubProvider",
        choices=[SimpleNamespace(message=SimpleNamespace(parsed=parsed, refusal=None))],
        usage=SimpleNamespace(prompt_tokens=100, completion_tokens=20, cost=0.001),
    )


class StubChatClient:
    """Returns `response_format(**fields)`, i.e. a real instance of whatever
    schema the caller asked for, built from `fields`."""

    def __init__(self, **fields):
        self._fields = fields
        self.calls: list[dict] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(parse=self._parse))

    def _parse(self, **kwargs):
        self.calls.append(kwargs)
        return _response(kwargs["response_format"](**self._fields))


class StubChatClientNoOutput(StubChatClient):
    """A refusal: the call succeeds but `message.parsed` is None."""

    def _parse(self, **kwargs):
        self.calls.append(kwargs)
        return _response(None)


class StubChatClientRaises(StubChatClient):
    """The SDK raising mid-parse, e.g. on output truncated mid-JSON."""

    def _parse(self, **kwargs):
        self.calls.append(kwargs)
        raise ValueError("Invalid JSON: EOF while parsing a string")
