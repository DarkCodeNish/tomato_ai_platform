"""Google Gemini provider adapter using the official google-genai SDK."""

import json
import time
from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types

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


class GeminiProvider(BaseLLMProvider):
    """Adapter for Google Gemini via google-genai SDK."""

    name = "gemini"

    def __init__(self, api_key: str) -> None:
        self._client = genai.Client(api_key=api_key)

    @staticmethod
    def _convert_messages(
        request: ChatCompletionRequest,
    ) -> tuple[str | None, list[genai_types.Content]]:
        system_instruction: str | None = None
        contents: list[genai_types.Content] = []
        for msg in request.messages:
            if msg.role == "system":
                system_instruction = msg.content or ""
                continue
            role = "model" if msg.role == "assistant" else "user"
            contents.append(
                genai_types.Content(
                    role=role,
                    parts=[genai_types.Part.from_text(text=msg.content or "")],
                )
            )
        return system_instruction, contents

    @staticmethod
    def _convert_tools(request: ChatCompletionRequest) -> list[genai_types.Tool] | None:
        if not request.tools:
            return None
        declarations = [
            genai_types.FunctionDeclaration(
                name=t.function.name,
                description=t.function.description or "",
                parameters=t.function.parameters or None,
            )
            for t in request.tools
        ]
        return [genai_types.Tool(function_declarations=declarations)]

    def _build_config(
        self, request: ChatCompletionRequest, system_instruction: str | None
    ) -> genai_types.GenerateContentConfig:
        config_kwargs: dict[str, Any] = {}
        if system_instruction is not None:
            config_kwargs["system_instruction"] = system_instruction
        if request.temperature is not None:
            config_kwargs["temperature"] = request.temperature
        if request.max_tokens is not None:
            config_kwargs["max_output_tokens"] = request.max_tokens
        tools = self._convert_tools(request)
        if tools is not None:
            config_kwargs["tools"] = tools
        return genai_types.GenerateContentConfig(**config_kwargs)

    @staticmethod
    def _map_exception(exc: Exception, timeout_seconds: float) -> Exception:
        if isinstance(exc, TimeoutError):
            return GatewayTimeoutError(timeout_seconds)
        if isinstance(exc, genai_errors.APIError):
            if exc.code in (401, 403):
                return AuthenticationError(f"Gemini authentication failed: {exc.message}")
            if exc.code == 429:
                return ProviderError(f"Gemini rate limit exceeded: {exc.message}", status_code=429)
            return ProviderError(f"Gemini API error ({exc.code}): {exc.message}")
        return ProviderError(f"Gemini request failed: {exc}")

    async def complete(self, request: ChatCompletionRequest) -> ProviderResult:
        start = time.perf_counter()
        system_instruction, contents = self._convert_messages(request)
        config = self._build_config(request, system_instruction)

        try:
            resp = await self._client.aio.models.generate_content(
                model=request.model,
                contents=contents,
                config=config,
            )
        except Exception as exc:
            raise self._map_exception(exc, request.timeout_seconds) from exc

        latency_ms = int((time.perf_counter() - start) * 1000)
        tool_calls: list[ToolCall] = []
        if resp.function_calls:
            for fc in resp.function_calls:
                tool_calls.append(
                    ToolCall(
                        id=f"call_{uuid4().hex[:12]}",
                        type="function",
                        function=FunctionCall(
                            name=fc.name or "",
                            arguments=json.dumps(fc.args or {}),
                        ),
                    )
                )

        usage = resp.usage_metadata
        return ProviderResult(
            model=request.model,
            provider=self.name,
            content=None if tool_calls else (resp.text or ""),
            tool_calls=tool_calls or None,
            finish_reason="tool_calls" if tool_calls else "stop",
            prompt_tokens=(usage.prompt_token_count or 0) if usage else 0,
            completion_tokens=(usage.candidates_token_count or 0) if usage else 0,
            latency_ms=latency_ms,
        )

    async def stream(self, request: ChatCompletionRequest) -> AsyncIterator[ProviderStreamDelta]:
        system_instruction, contents = self._convert_messages(request)
        config = self._build_config(request, system_instruction)

        try:
            yield ProviderStreamDelta(role="assistant")
            async for chunk in await self._client.aio.models.generate_content_stream(
                model=request.model,
                contents=contents,
                config=config,
            ):
                if chunk.text:
                    yield ProviderStreamDelta(content=chunk.text)
            yield ProviderStreamDelta(finish_reason="stop")
        except Exception as exc:
            raise self._map_exception(exc, request.timeout_seconds) from exc

    async def health_check(self) -> bool:
        """Verify Gemini API connectivity and credentials."""
        try:
            await self._client.aio.models.list()
            return True
        except Exception:  # noqa: BLE001
            return False
