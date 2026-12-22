"""Intelligent routing, circuit breaker, exponential backoff, and fallback."""

import asyncio
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Literal

from services.gateway.app.errors import (
    AuthenticationError,
    GatewayError,
    GatewayTimeoutError,
    ProviderError,
)
from services.gateway.app.providers import BaseLLMProvider, ProviderResult
from services.gateway.app.schemas import ChatCompletionRequest

RoutingStrategy = Literal["cheapest", "fastest", "best_quality"]


class CircuitState(str, Enum):
    """Circuit breaker states."""

    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"


@dataclass
class ProviderModelConfig:
    """Metadata and live metrics for a provider+model pair."""

    provider_name: str
    model_name: str
    provider: BaseLLMProvider
    input_token_price: float
    output_token_price: float
    quality_score: float
    measured_latency_ms: float = 100.0
    available: bool = True
    capabilities: set[str] = field(default_factory=lambda: {"chat", "streaming", "tools"})

    @property
    def total_price(self) -> float:
        return self.input_token_price + self.output_token_price


class CircuitBreaker:
    """Per-provider circuit breaker with CLOSED, OPEN, and HALF_OPEN states."""

    def __init__(self, failure_threshold: int = 3, recovery_timeout_s: float = 30.0) -> None:
        self.failure_threshold = failure_threshold
        self.recovery_timeout_s = recovery_timeout_s
        self.state: CircuitState = CircuitState.CLOSED
        self.failure_count: int = 0
        self.opened_at: float = 0.0

    def allow_request(self) -> bool:
        if self.state == CircuitState.CLOSED:
            return True
        if self.state == CircuitState.OPEN:
            if (time.monotonic() - self.opened_at) >= self.recovery_timeout_s:
                self.state = CircuitState.HALF_OPEN
                return True
            return False
        # HALF_OPEN allows a probe request
        return True

    def record_success(self) -> None:
        self.failure_count = 0
        self.state = CircuitState.CLOSED

    def record_failure(self) -> None:
        if self.state == CircuitState.HALF_OPEN:
            self.state = CircuitState.OPEN
            self.opened_at = time.monotonic()
            return
        self.failure_count += 1
        if self.failure_count >= self.failure_threshold:
            self.state = CircuitState.OPEN
            self.opened_at = time.monotonic()


class TeamPolicyStore:
    """Stores per-team routing strategies."""

    def __init__(self) -> None:
        self._policies: dict[str, RoutingStrategy] = {}

    def set_policy(self, team_id: str, strategy: RoutingStrategy) -> None:
        self._policies[team_id] = strategy

    def get_policy(self, team_id: str) -> RoutingStrategy:
        return self._policies.get(team_id, "cheapest")


def is_retryable_error(exc: Exception) -> bool:
    """Return True for 429, 5xx, timeouts, and connection failures; False for 400/401."""
    if isinstance(exc, AuthenticationError):
        return False
    if isinstance(exc, (GatewayTimeoutError, TimeoutError, ConnectionError, OSError)):
        return True
    if isinstance(exc, ProviderError):
        return exc.status_code == 429 or exc.status_code >= 500
    if isinstance(exc, GatewayError):
        return exc.status_code == 429 or exc.status_code >= 500
    return False


def parse_chaos_header(header_value: str | None) -> str | None:
    """Parse 'X-Tomato-Chaos: fail-provider=<name>' and return <name> if present."""
    if not header_value:
        return None
    for part in header_value.split(","):
        part = part.strip()
        if part.startswith("fail-provider="):
            name = part.split("=", 1)[1].strip()
            return name or None
    return None


class ResilientRouter:
    """Selects models by team policy and executes requests with retries, circuit breaking, and fallback."""

    def __init__(
        self,
        *,
        max_retries_per_provider: int = 1,
        base_backoff_s: float = 0.05,
        failure_threshold: int = 3,
        recovery_timeout_s: float = 30.0,
    ) -> None:
        self.max_retries_per_provider = max_retries_per_provider
        self.base_backoff_s = base_backoff_s
        self.failure_threshold = failure_threshold
        self.recovery_timeout_s = recovery_timeout_s
        self._configs: list[ProviderModelConfig] = []
        self._breakers: dict[str, CircuitBreaker] = {}
        self.team_policies = TeamPolicyStore()

    def register(self, config: ProviderModelConfig) -> None:
        self._configs.append(config)
        if config.provider_name not in self._breakers:
            self._breakers[config.provider_name] = CircuitBreaker(
                failure_threshold=self.failure_threshold,
                recovery_timeout_s=self.recovery_timeout_s,
            )

    def list_provider_names(self) -> list[str]:
        """Return unique registered provider names in registration order."""
        seen: list[str] = []
        for cfg in self._configs:
            if cfg.provider_name not in seen:
                seen.append(cfg.provider_name)
        return seen

    def get_breaker(self, provider_name: str) -> CircuitBreaker:
        return self._breakers[provider_name]

    def rank_candidates(
        self,
        *,
        requested_model: str,
        strategy: RoutingStrategy,
        chaos_fail_provider: str | None = None,
    ) -> list[ProviderModelConfig]:
        """Return eligible provider configs ordered by strategy or exact model."""
        eligible = [
            c
            for c in self._configs
            if c.available
            and c.provider_name != chaos_fail_provider
            and self._breakers[c.provider_name].allow_request()
        ]
        if requested_model != "auto":
            exact = [c for c in eligible if c.model_name == requested_model]
            others = [c for c in eligible if c.model_name != requested_model]
            return exact + others

        if strategy == "cheapest":
            return sorted(eligible, key=lambda c: c.total_price)
        if strategy == "fastest":
            return sorted(eligible, key=lambda c: c.measured_latency_ms)
        if strategy == "best_quality":
            return sorted(eligible, key=lambda c: c.quality_score, reverse=True)
        return eligible

    async def execute(
        self,
        request: ChatCompletionRequest,
        *,
        team_id: str,
        chaos_fail_provider: str | None = None,
    ) -> ProviderResult:
        """Execute a completion with exponential backoff, circuit breaking, and fallback."""
        strategy = self.team_policies.get_policy(team_id)
        candidates = self.rank_candidates(
            requested_model=request.model,
            strategy=strategy,
            chaos_fail_provider=chaos_fail_provider,
        )
        if not candidates:
            raise ProviderError("All providers are currently unavailable.", status_code=503)

        last_error: Exception | None = None
        for cfg in candidates:
            breaker = self._breakers[cfg.provider_name]
            routed_req = request.model_copy(update={"model": cfg.model_name})

            for attempt in range(self.max_retries_per_provider + 1):
                try:
                    result = await asyncio.wait_for(
                        cfg.provider.complete(routed_req),
                        timeout=routed_req.timeout_seconds,
                    )
                    breaker.record_success()
                    return result
                except Exception as exc:  # noqa: BLE001
                    last_error = exc
                    if not is_retryable_error(exc):
                        raise
                    breaker.record_failure()
                    if attempt < self.max_retries_per_provider:
                        await asyncio.sleep(self.base_backoff_s * (2**attempt))

        if isinstance(last_error, GatewayError):
            raise last_error
        raise ProviderError(
            f"All eligible providers failed: {last_error}", status_code=503
        )


_default_router = ResilientRouter()


def get_resilient_router() -> ResilientRouter:
    """Return the active ResilientRouter."""
    return _default_router
