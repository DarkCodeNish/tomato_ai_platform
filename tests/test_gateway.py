"""Unit tests for the Tomato AI API Gateway (POST /v1/chat/completions).

Note: These are unit tests using an in-memory test double implementing BaseLLMProvider.
Real-provider integration tests (OpenAI / Gemini) will be added in the provider phase.
"""

from collections.abc import AsyncIterator
import json
import pytest
from fastapi.testclient import TestClient

from services.gateway.app.auth import get_api_key_store
from services.gateway.app.errors import ProviderError
from services.gateway.app.main import app
from services.gateway.app.providers import (
    BaseLLMProvider,
    ProviderResult,
    ProviderStreamDelta,
    get_provider_registry,
)
from services.gateway.app.schemas import ChatCompletionRequest, FunctionCall, ToolCall


class StubProvider(BaseLLMProvider):
    """Deterministic in-memory provider for unit testing gateway contracts."""

    name = "stub"

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail

    async def complete(self, request: ChatCompletionRequest) -> ProviderResult:
        if self.fail:
            raise ProviderError("Upstream provider unavailable")

        if request.tools:
            return ProviderResult(
                model=request.model,
                content=None,
                tool_calls=[
                    ToolCall(
                        id="call_abc123",
                        type="function",
                        function=FunctionCall(
                            name=request.tools[0].function.name,
                            arguments='{"city": "San Francisco"}',
                        ),
                    )
                ],
                finish_reason="tool_calls",
                prompt_tokens=15,
                completion_tokens=10,
            )

        return ProviderResult(
            model=request.model,
            content="Hello from stub provider!",
            finish_reason="stop",
            prompt_tokens=10,
            completion_tokens=5,
        )

    async def stream(self, request: ChatCompletionRequest) -> AsyncIterator[ProviderStreamDelta]:
        if self.fail:
            raise ProviderError("Upstream stream failed")
        yield ProviderStreamDelta(role="assistant")
        yield ProviderStreamDelta(content="Hello ")
        yield ProviderStreamDelta(content="world!")
        yield ProviderStreamDelta(finish_reason="stop")


@pytest.fixture(autouse=True)
def setup_gateway_state() -> None:
    """Register a valid team API key and stub models for unit tests."""
    store = get_api_key_store()
    store.register("tomato-test-key", team_id="team-1", team_name="alpha")

    registry = get_provider_registry()
    registry.register_model("gpt-4o-mini", StubProvider(), is_default_auto=True)
    registry.register_model("failing-model", StubProvider(fail=True))


client = TestClient(app)


def test_missing_api_key() -> None:
    resp = client.post(
        "/v1/chat/completions",
        json={"model": "gpt-4o-mini", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "invalid_api_key"


def test_invalid_api_key() -> None:
    resp = client.post(
        "/v1/chat/completions",
        headers={"Authorization": "Bearer wrong-key"},
        json={"model": "gpt-4o-mini", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "invalid_api_key"


def test_valid_api_key_and_non_streaming_response() -> None:
    resp = client.post(
        "/v1/chat/completions",
        headers={"Authorization": "Bearer tomato-test-key"},
        json={"model": "gpt-4o-mini", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["object"] == "chat.completion"
    assert body["model"] == "gpt-4o-mini"
    assert body["choices"][0]["message"]["role"] == "assistant"
    assert body["choices"][0]["message"]["content"] == "Hello from stub provider!"
    assert body["usage"]["total_tokens"] == 15


def test_auto_model_routing() -> None:
    resp = client.post(
        "/v1/chat/completions",
        headers={"Authorization": "Bearer tomato-test-key"},
        json={"model": "auto", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert resp.status_code == 200
    assert resp.json()["model"] == "gpt-4o-mini"


def test_streaming_response_sse() -> None:
    resp = client.post(
        "/v1/chat/completions",
        headers={"Authorization": "Bearer tomato-test-key"},
        json={
            "model": "gpt-4o-mini",
            "messages": [{"role": "user", "content": "hi"}],
            "stream": True,
        },
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    lines = [line for line in resp.text.splitlines() if line.startswith("data: ")]
    assert lines[-1] == "data: [DONE]"
    first_chunk = json.loads(lines[0].removeprefix("data: "))
    assert first_chunk["object"] == "chat.completion.chunk"


def test_tool_call_request() -> None:
    resp = client.post(
        "/v1/chat/completions",
        headers={"Authorization": "Bearer tomato-test-key"},
        json={
            "model": "gpt-4o-mini",
            "messages": [{"role": "user", "content": "What is the weather in SF?"}],
            "tools": [
                {
                    "type": "function",
                    "function": {
                        "name": "get_weather",
                        "description": "Get weather",
                        "parameters": {"type": "object", "properties": {"city": {"type": "string"}}},
                    },
                }
            ],
        },
    )
    assert resp.status_code == 200
    choice = resp.json()["choices"][0]
    assert choice["finish_reason"] == "tool_calls"
    assert choice["message"]["tool_calls"][0]["function"]["name"] == "get_weather"


def test_unknown_model() -> None:
    resp = client.post(
        "/v1/chat/completions",
        headers={"Authorization": "Bearer tomato-test-key"},
        json={"model": "nonexistent-model", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "model_not_found"


def test_provider_error() -> None:
    resp = client.post(
        "/v1/chat/completions",
        headers={"Authorization": "Bearer tomato-test-key"},
        json={"model": "failing-model", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert resp.status_code == 502
    assert resp.json()["error"]["code"] == "provider_error"


def test_invalid_request_empty_messages() -> None:
    resp = client.post(
        "/v1/chat/completions",
        headers={"Authorization": "Bearer tomato-test-key"},
        json={"model": "gpt-4o-mini", "messages": []},
    )
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "invalid_request"


def test_malformed_request_json() -> None:
    resp = client.post(
        "/v1/chat/completions",
        headers={
            "Authorization": "Bearer tomato-test-key",
            "Content-Type": "application/json",
        },
        content="{not-valid-json",
    )
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "invalid_request"
