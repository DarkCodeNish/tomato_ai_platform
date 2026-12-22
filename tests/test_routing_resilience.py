"""Unit tests for intelligent routing, circuit breaker, fallback, and chaos header."""

from collections.abc import AsyncIterator
import time
import pytest
from fastapi.testclient import TestClient

from services.gateway.app.auth import get_api_key_store
from services.gateway.app.errors import GatewayTimeoutError, ProviderError
from services.gateway.app.main import app
from services.gateway.app.providers import (
    BaseLLMProvider,
    ProviderResult,
    ProviderStreamDelta,
)
from services.gateway.app.routing import (
    CircuitState,
    ProviderModelConfig,
    ResilientRouter,
    get_resilient_router,
)
from services.gateway.app.schemas import ChatCompletionRequest, ChatMessage


class MockRoutingProvider(BaseLLMProvider):
    """Controllable test double for routing and resilience tests."""

    def __init__(self, name: str, *, fail_exc: Exception | None = None) -> None:
        self.name = name
        self.fail_exc = fail_exc
        self.calls = 0

    async def complete(self, request: ChatCompletionRequest) -> ProviderResult:
        self.calls += 1
        if self.fail_exc is not None:
            raise self.fail_exc
        return ProviderResult(
            model=request.model,
            provider=self.name,
            content=f"ok from {self.name}:{request.model}",
        )

    async def stream(self, request: ChatCompletionRequest) -> AsyncIterator[ProviderStreamDelta]:
        yield ProviderStreamDelta(content="ok", finish_reason="stop")


def _make_request(model: str = "auto") -> ChatCompletionRequest:
    return ChatCompletionRequest(
        model=model,
        messages=[ChatMessage(role="user", content="hello")],
    )


async def test_cheapest_fastest_best_quality_and_auto_routing() -> None:
    router = ResilientRouter(max_retries_per_provider=0)
    cheap = MockRoutingProvider("cheap_prov")
    fast = MockRoutingProvider("fast_prov")
    quality = MockRoutingProvider("quality_prov")

    router.register(
        ProviderModelConfig(
            provider_name="cheap_prov",
            model_name="m-cheap",
            provider=cheap,
            input_token_price=0.0001,
            output_token_price=0.0001,
            quality_score=0.70,
            measured_latency_ms=300.0,
        )
    )
    router.register(
        ProviderModelConfig(
            provider_name="fast_prov",
            model_name="m-fast",
            provider=fast,
            input_token_price=0.001,
            output_token_price=0.001,
            quality_score=0.80,
            measured_latency_ms=50.0,
        )
    )
    router.register(
        ProviderModelConfig(
            provider_name="quality_prov",
            model_name="m-quality",
            provider=quality,
            input_token_price=0.01,
            output_token_price=0.01,
            quality_score=0.99,
            measured_latency_ms=500.0,
        )
    )

    router.team_policies.set_policy("t-cheap", "cheapest")
    router.team_policies.set_policy("t-fast", "fastest")
    router.team_policies.set_policy("t-qual", "best_quality")

    assert (await router.execute(_make_request("auto"), team_id="t-cheap")).model == "m-cheap"
    assert (await router.execute(_make_request("auto"), team_id="t-fast")).model == "m-fast"
    assert (await router.execute(_make_request("auto"), team_id="t-qual")).model == "m-quality"


@pytest.mark.parametrize(
    "exc",
    [
        ProviderError("rate limited", status_code=429),
        ProviderError("server error", status_code=500),
        GatewayTimeoutError(1.0),
    ],
)
async def test_fallback_on_429_500_and_timeout(exc: Exception) -> None:
    router = ResilientRouter(max_retries_per_provider=0)
    primary = MockRoutingProvider("primary", fail_exc=exc)
    secondary = MockRoutingProvider("secondary")

    router.register(
        ProviderModelConfig(
            provider_name="primary",
            model_name="m-1",
            provider=primary,
            input_token_price=0.0001,
            output_token_price=0.0001,
            quality_score=0.9,
        )
    )
    router.register(
        ProviderModelConfig(
            provider_name="secondary",
            model_name="m-2",
            provider=secondary,
            input_token_price=0.001,
            output_token_price=0.001,
            quality_score=0.8,
        )
    )

    res = await router.execute(_make_request("auto"), team_id="team-a")
    assert res.provider == "secondary"
    assert res.model == "m-2"


async def test_circuit_breaker_opening_and_half_open_recovery() -> None:
    router = ResilientRouter(
        max_retries_per_provider=0,
        failure_threshold=2,
        recovery_timeout_s=0.05,
    )
    flaky = MockRoutingProvider(
        "flaky", fail_exc=ProviderError("down", status_code=503)
    )
    router.register(
        ProviderModelConfig(
            provider_name="flaky",
            model_name="m-flaky",
            provider=flaky,
            input_token_price=0.001,
            output_token_price=0.001,
            quality_score=0.9,
        )
    )

    for _ in range(2):
        with pytest.raises(ProviderError):
            await router.execute(_make_request("auto"), team_id="team-a")

    breaker = router.get_breaker("flaky")
    assert breaker.state == CircuitState.OPEN

    # Immediately blocked without calling provider
    calls_before = flaky.calls
    with pytest.raises(ProviderError):
        await router.execute(_make_request("auto"), team_id="team-a")
    assert flaky.calls == calls_before

    # Wait for recovery timeout -> HALF_OPEN -> success -> CLOSED
    time.sleep(0.06)
    flaky.fail_exc = None
    res = await router.execute(_make_request("auto"), team_id="team-a")
    assert res.provider == "flaky"
    assert breaker.state == CircuitState.CLOSED


async def test_all_providers_unavailable() -> None:
    router = ResilientRouter(max_retries_per_provider=0)
    router.register(
        ProviderModelConfig(
            provider_name="down",
            model_name="m-down",
            provider=MockRoutingProvider("down"),
            input_token_price=0.001,
            output_token_price=0.001,
            quality_score=0.9,
            available=False,
        )
    )
    with pytest.raises(ProviderError) as exc_info:
        await router.execute(_make_request("auto"), team_id="team-a")
    assert exc_info.value.status_code == 503


def test_chaos_header_fallback_and_eval_providers_endpoint() -> None:
    store = get_api_key_store()
    store.register("chaos-key", team_id="team-chaos", team_name="chaos-team")

    router = get_resilient_router()
    router._configs.clear()
    router._breakers.clear()
    router.register(
        ProviderModelConfig(
            provider_name="openai",
            model_name="gpt-4o-mini",
            provider=MockRoutingProvider("openai"),
            input_token_price=0.0001,
            output_token_price=0.0001,
            quality_score=0.9,
        )
    )
    router.register(
        ProviderModelConfig(
            provider_name="gemini",
            model_name="gemini-2.5-flash",
            provider=MockRoutingProvider("gemini"),
            input_token_price=0.0002,
            output_token_price=0.0002,
            quality_score=0.88,
        )
    )

    client = TestClient(app)

    eval_resp = client.get("/api/eval/providers")
    assert eval_resp.status_code == 200
    assert eval_resp.json() == {"providers": ["openai", "gemini"]}

    chaos_resp = client.post(
        "/v1/chat/completions",
        headers={
            "Authorization": "Bearer chaos-key",
            "X-Tomato-Chaos": "fail-provider=openai",
        },
        json={"model": "auto", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert chaos_resp.status_code == 200
    assert chaos_resp.json()["model"] == "gemini-2.5-flash"

    # Verify openai was NOT globally disabled
    normal_resp = client.post(
        "/v1/chat/completions",
        headers={"Authorization": "Bearer chaos-key"},
        json={"model": "auto", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert normal_resp.status_code == 200
    assert normal_resp.json()["model"] == "gpt-4o-mini"
