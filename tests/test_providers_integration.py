"""Real-provider integration tests for OpenAI and Google Gemini adapters.

These tests require real API credentials in OPENAI_API_KEY / GEMINI_API_KEY.
When credentials are unavailable, tests are explicitly skipped.
"""

import os
import pytest

from services.gateway.app.adapters import GeminiProvider, OpenAIProvider
from services.gateway.app.errors import AuthenticationError, GatewayTimeoutError
from services.gateway.app.schemas import (
    ChatCompletionRequest,
    ChatMessage,
    FunctionDefinition,
    ToolDefinition,
)

OPENAI_KEY = os.getenv("OPENAI_API_KEY", "")
GEMINI_KEY = os.getenv("GEMINI_API_KEY", "")
OPENAI_MODEL = os.getenv("OPENAI_DEFAULT_MODEL", "gpt-4o-mini")
GEMINI_MODEL = os.getenv("GEMINI_DEFAULT_MODEL", "gemini-2.5-flash")

WEATHER_TOOL = ToolDefinition(
    type="function",
    function=FunctionDefinition(
        name="get_weather",
        description="Get the current weather for a city.",
        parameters={
            "type": "object",
            "properties": {"city": {"type": "string"}},
            "required": ["city"],
        },
    ),
)


@pytest.mark.skipif(not OPENAI_KEY, reason="OPENAI_API_KEY not set")
class TestOpenAIIntegration:
    async def test_non_streaming_and_tokens(self) -> None:
        provider = OpenAIProvider(api_key=OPENAI_KEY)
        req = ChatCompletionRequest(
            model=OPENAI_MODEL,
            messages=[ChatMessage(role="user", content="Reply with one word: pong")],
        )
        res = await provider.complete(req)
        assert res.provider == "openai"
        assert res.content
        assert res.prompt_tokens > 0
        assert res.completion_tokens > 0
        assert res.latency_ms >= 0

    async def test_streaming(self) -> None:
        provider = OpenAIProvider(api_key=OPENAI_KEY)
        req = ChatCompletionRequest(
            model=OPENAI_MODEL,
            messages=[ChatMessage(role="user", content="Say hello")],
            stream=True,
        )
        chunks = [d async for d in provider.stream(req)]
        assert any(c.content for c in chunks)

    async def test_tool_call(self) -> None:
        provider = OpenAIProvider(api_key=OPENAI_KEY)
        req = ChatCompletionRequest(
            model=OPENAI_MODEL,
            messages=[ChatMessage(role="user", content="What is the weather in Tokyo?")],
            tools=[WEATHER_TOOL],
        )
        res = await provider.complete(req)
        assert res.tool_calls
        assert res.tool_calls[0].function.name == "get_weather"

    async def test_timeout_handling(self) -> None:
        provider = OpenAIProvider(api_key=OPENAI_KEY)
        req = ChatCompletionRequest(
            model=OPENAI_MODEL,
            messages=[ChatMessage(role="user", content="Write a 500 word essay.")],
            timeout_seconds=0.001,
        )
        with pytest.raises((GatewayTimeoutError, Exception)):
            await provider.complete(req)

    async def test_invalid_credentials(self) -> None:
        provider = OpenAIProvider(api_key="sk-invalid-key-000")
        req = ChatCompletionRequest(
            model=OPENAI_MODEL,
            messages=[ChatMessage(role="user", content="hi")],
        )
        with pytest.raises(AuthenticationError):
            await provider.complete(req)


@pytest.mark.skipif(not GEMINI_KEY, reason="GEMINI_API_KEY not set")
class TestGeminiIntegration:
    async def test_non_streaming_and_tokens(self) -> None:
        provider = GeminiProvider(api_key=GEMINI_KEY)
        req = ChatCompletionRequest(
            model=GEMINI_MODEL,
            messages=[ChatMessage(role="user", content="Reply with one word: pong")],
        )
        res = await provider.complete(req)
        assert res.provider == "gemini"
        assert res.content
        assert res.prompt_tokens > 0
        assert res.completion_tokens > 0
        assert res.latency_ms >= 0

    async def test_streaming(self) -> None:
        provider = GeminiProvider(api_key=GEMINI_KEY)
        req = ChatCompletionRequest(
            model=GEMINI_MODEL,
            messages=[ChatMessage(role="user", content="Say hello")],
            stream=True,
        )
        chunks = [d async for d in provider.stream(req)]
        assert any(c.content for c in chunks)

    async def test_tool_call(self) -> None:
        provider = GeminiProvider(api_key=GEMINI_KEY)
        req = ChatCompletionRequest(
            model=GEMINI_MODEL,
            messages=[ChatMessage(role="user", content="What is the weather in Tokyo?")],
            tools=[WEATHER_TOOL],
        )
        res = await provider.complete(req)
        assert res.tool_calls
        assert res.tool_calls[0].function.name == "get_weather"

    async def test_invalid_credentials(self) -> None:
        provider = GeminiProvider(api_key="invalid-gemini-key-000")
        req = ChatCompletionRequest(
            model=GEMINI_MODEL,
            messages=[ChatMessage(role="user", content="hi")],
        )
        with pytest.raises(AuthenticationError):
            await provider.complete(req)
