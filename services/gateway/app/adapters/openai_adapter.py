"""OpenAI provider adapter using the official openai AsyncOpenAI SDK."""

import time
from collections.abc import AsyncIterator
from typing import Any

import openai
from openai import AsyncOpenAI

from services.gateway.app.errors import (
    AuthenticationError,
    GatewayTimeoutError,
    ProviderError,
)
from services.gateway.app.providers import (
    BaseLLMProvider,
    ProviderResult,
    ProviderStreamDelta,
)
from services.gateway.app.schemas import ChatCompletionRequest, FunctionCall, ToolCall
from services.gateway.app.tools import serialize_tools


class OpenAIProvider(BaseLLMProvider):
    """Adapter for OpenAI Chat Completions API."""

    name = "openai"

    def __init__(self, api_key: str) -> None:
        self._client = AsyncOpenAI(api_key=api_key)

    def _build_kwargs(self, request: ChatCompletionRequest, *, stream: bool) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "model": request.model,
            "messages": [m.model_dump(exclude_none=True) for m in request.messages],
            "stream": stream,
            "timeout": request.timeout_seconds,
        }
        if request.temperature is not None:
            kwargs["temperature"] = request.temperature
        if request.max_tokens is not None:
            kwargs["max_tokens"] = request.max_tokens
        if request.tools:
            kwargs["tools"] = serialize_tools(request.tools)
        if request.tool_choice is not None:
            kwargs["tool_choice"] = request.tool_choice
        return kwargs

    @staticmethod
    def _map_exception(exc: Exception, timeout_seconds: float) -> Exception:
        if isinstance(exc, openai.AuthenticationError):
            return AuthenticationError(f"OpenAI authentication failed: {exc}")
        if isinstance(exc, openai.RateLimitError):
            return ProviderError(f"OpenAI rate limit exceeded: {exc}", status_code=429)
        if isinstance(exc, openai.APITimeoutError):
            return GatewayTimeoutError(timeout_seconds)
        if isinstance(exc, openai.APIStatusError):
            return ProviderError(f"OpenAI API error ({exc.status_code}): {exc.message}")
        return ProviderError(f"OpenAI request failed: {exc}")

    async def complete(self, request: ChatCompletionRequest) -> ProviderResult:
        start = time.perf_counter()
        try:
            resp = await self._client.chat.completions.create(
                **self._build_kwargs(request, stream=False)
            )
        except Exception as exc:
            raise self._map_exception(exc, request.timeout_seconds) from exc

        latency_ms = int((time.perf_counter() - start) * 1000)
        choice = resp.choices[0]
        tool_calls = None
        if choice.message.tool_calls:
            tool_calls = [
                ToolCall(
                    id=tc.id,
                    type="function",
                    function=FunctionCall(
                        name=tc.function.name,
                        arguments=tc.function.arguments,
                    ),
                )
                for tc in choice.message.tool_calls
            ]

        usage = resp.usage
        return ProviderResult(
            model=resp.model,
            provider=self.name,
            content=choice.message.content,
            tool_calls=tool_calls,
            finish_reason=choice.finish_reason or "stop",
            prompt_tokens=usage.prompt_tokens if usage else 0,
            completion_tokens=usage.completion_tokens if usage else 0,
            latency_ms=latency_ms,
        )

    async def stream(self, request: ChatCompletionRequest) -> AsyncIterator[ProviderStreamDelta]:
        try:
            stream_resp = await self._client.chat.completions.create(
                **self._build_kwargs(request, stream=True)
            )
            async for chunk in stream_resp:
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta
                tool_calls = None
                if delta.tool_calls:
                    tool_calls = [tc.model_dump(exclude_none=True) for tc in delta.tool_calls]
                yield ProviderStreamDelta(
                    role=delta.role,
                    content=delta.content,
                    tool_calls=tool_calls,
                    finish_reason=chunk.choices[0].finish_reason,
                )
        except Exception as exc:
            raise self._map_exception(exc, request.timeout_seconds) from exc

    async def health_check(self) -> bool:
        """Verify OpenAI API connectivity and credentials."""
        try:
            await self._client.models.list()
            return True
        except Exception:  # noqa: BLE001
            return False
