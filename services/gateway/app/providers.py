"""Provider abstraction, registry, and model routing."""

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from services.gateway.app.errors import UnknownModelError
from services.gateway.app.schemas import ChatCompletionRequest, ToolCall


@dataclass
class ProviderResult:
    """Normalized internal result returned by a provider adapter."""

    model: str
    provider: str = ""
    content: str | None = None
    tool_calls: list[ToolCall] | None = None
    finish_reason: str = "stop"
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0


@dataclass
class ProviderStreamDelta:
    """Normalized internal delta yielded by a streaming provider adapter."""

    role: str | None = None
    content: str | None = None
    tool_calls: list[dict[str, Any]] | None = None
    finish_reason: str | None = None


class BaseLLMProvider(ABC):
    """Abstract base class for all LLM provider adapters."""

    name: str

    @abstractmethod
    async def complete(self, request: ChatCompletionRequest) -> ProviderResult:
        """Execute a non-streaming chat completion."""

    @abstractmethod
    def stream(self, request: ChatCompletionRequest) -> AsyncIterator[ProviderStreamDelta]:
        """Execute a streaming chat completion."""


@dataclass
class ProviderRegistry:
    """Maps model names to provider adapters and supports 'auto' routing."""

    _model_map: dict[str, BaseLLMProvider] = field(default_factory=dict)
    _default_auto_model: str | None = None

    def register_model(
        self, model: str, provider: BaseLLMProvider, *, is_default_auto: bool = False
    ) -> None:
        self._model_map[model] = provider
        if is_default_auto or self._default_auto_model is None:
            self._default_auto_model = model

    def resolve(self, requested_model: str) -> tuple[str, BaseLLMProvider]:
        """Resolve a requested model (or 'auto') to (resolved_model, provider)."""
        target_model = requested_model
        if requested_model == "auto":
            if self._default_auto_model is None:
                raise UnknownModelError("auto")
            target_model = self._default_auto_model

        provider = self._model_map.get(target_model)
        if provider is None:
            raise UnknownModelError(requested_model)
        return target_model, provider


_default_registry = ProviderRegistry()


def get_provider_registry() -> ProviderRegistry:
    """Return the active provider registry."""
    return _default_registry
