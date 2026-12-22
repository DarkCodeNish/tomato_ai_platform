"""Unit tests for team management, hashed API keys, RPM limits, and INR budget accounting."""

import asyncio
from decimal import Decimal
import pytest
from fastapi.testclient import TestClient

from services.control_plane.app.main import app as control_plane_app
from services.gateway.app.main import app as gateway_app
from services.gateway.app.providers import BaseLLMProvider, ProviderResult, ProviderStreamDelta
from services.gateway.app.routing import ProviderModelConfig, get_resilient_router
from services.gateway.app.schemas import ChatCompletionRequest
from shared.accounting import (
    AccountingService,
    BudgetExceededError,
    RateLimitExceededError,
    hash_api_key,
)
from shared.config import get_settings


class _DummyProvider(BaseLLMProvider):
    name = "dummy"

    async def complete(self, request: ChatCompletionRequest) -> ProviderResult:
        return ProviderResult(model=request.model, provider="dummy", content="ok")

    async def stream(self, request: ChatCompletionRequest):
        yield ProviderStreamDelta(content="ok", finish_reason="stop")


def test_api_key_hashing_isolation_and_revocation() -> None:
    svc = AccountingService()
    team_a, key_a = svc.create_team_with_key(name="team-a", rpm=60, budget_inr=500)
    team_b, key_b = svc.create_team_with_key(name="team-b", rpm=60, budget_inr=500)

    assert key_a != key_b
    assert key_a not in svc._keys_by_hash
    assert hash_api_key(key_a) in svc._keys_by_hash

    res_a = svc.validate_key(key_a)
    assert res_a is not None and res_a[0].team_id == team_a.team_id
    res_b = svc.validate_key(key_b)
    assert res_b is not None and res_b[0].team_id == team_b.team_id

    assert svc.revoke_key(key_a) is True
    assert svc.validate_key(key_a) is None


def test_rpm_enforcement_and_http_429(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENABLE_EVAL_HOOKS", "true")
    get_settings.cache_clear()

    router = get_resilient_router()
    router._configs.clear()
    router._breakers.clear()
    router.register(
        ProviderModelConfig(
            provider_name="dummy",
            model_name="dummy-1",
            provider=_DummyProvider(),
            input_token_price=0.0001,
            output_token_price=0.0001,
            quality_score=0.9,
        )
    )

    cp_client = TestClient(control_plane_app)
    resp = cp_client.post("/api/eval/team", json={"rpm": 2, "budget_inr": 100})
    assert resp.status_code == 200
    api_key = resp.json()["api_key"]

    gw_client = TestClient(gateway_app)
    payload = {"model": "auto", "messages": [{"role": "user", "content": "hi"}]}
    headers = {"Authorization": f"Bearer {api_key}"}

    assert gw_client.post("/v1/chat/completions", headers=headers, json=payload).status_code == 200
    assert gw_client.post("/v1/chat/completions", headers=headers, json=payload).status_code == 200
    r3 = gw_client.post("/v1/chat/completions", headers=headers, json=payload)
    assert r3.status_code == 429
    assert r3.json()["error"]["code"] == "rate_limit_exceeded"


async def test_concurrent_budget_enforcement_and_idempotent_charging() -> None:
    svc = AccountingService()
    team, key = svc.create_team_with_key(name="concurrent", rpm=100, budget_inr=Decimal("10.0000"))
    _, key_rec = svc.validate_key(key)  # type: ignore[misc]

    # 5 concurrent requests each costing 3.0 INR -> only 3 can succeed (9.0 <= 10.0), 2 must fail
    async def charge(idx: int) -> bool:
        try:
            return await svc.record_usage(
                request_id=f"req-{idx}",
                team_id=team.team_id,
                key_id=key_rec.key_id,
                provider="openai",
                model="gpt-4o-mini",
                input_tokens=100,
                output_tokens=50,
                cost_inr=Decimal("3.000000"),
                token_source="provider",
            )
        except BudgetExceededError:
            return False

    results = await asyncio.gather(*(charge(i) for i in range(5)))
    assert results.count(True) == 3
    assert results.count(False) == 2

    # Duplicate request_id must not double-charge
    dup = await svc.record_usage(
        request_id="req-0",
        team_id=team.team_id,
        key_id=key_rec.key_id,
        provider="openai",
        model="gpt-4o-mini",
        input_tokens=100,
        output_tokens=50,
        cost_inr=Decimal("3.000000"),
        token_source="provider",
    )
    assert dup is False
    stats = svc.get_team_stats(team.team_id)
    assert stats is not None
    assert stats["spent_inr"] == 9.0
    assert stats["tokens_used"] == 450


def test_eval_team_hook_disabled_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENABLE_EVAL_HOOKS", "false")
    get_settings.cache_clear()
    cp_client = TestClient(control_plane_app)
    resp = cp_client.post("/api/eval/team", json={"rpm": 60, "budget_inr": 1000})
    assert resp.status_code == 404
