"""Unit tests for asynchronous tracing, Redis Streams resilience, and real metrics."""

from datetime import datetime, timedelta, timezone
import json
import pytest

from services.trace_worker.app.main import process_stream_entry
from shared.tracing import (
    TracePayload,
    TraceStore,
    get_trace_store,
    publish_trace_nonblocking,
    safe_api_key_id,
)


def test_safe_api_key_id_never_exposes_raw_key() -> None:
    raw = "tmt_super_secret_key_value_12345"
    key_id = safe_api_key_id(raw)
    assert key_id.startswith("key_")
    assert raw not in key_id
    assert "super_secret" not in key_id


async def test_publish_nonblocking_when_redis_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    async def failing_publish(_stream: str, _payload: dict) -> str:
        raise ConnectionError("Redis unavailable")

    monkeypatch.setattr("shared.tracing.publish_stream_event", failing_publish)
    store = get_trace_store()
    before = store.health.queue_failures

    ok = await publish_trace_nonblocking(
        TracePayload(team_id="team-1", api_key_id="key_abc123", provider="openai", model="gpt-4o-mini")
    )
    assert ok is False
    assert store.health.queue_failures == before + 1


async def test_duplicate_trace_id_handling_and_worker_persistence() -> None:
    store = get_trace_store()
    before_processed = store.health.processed_count
    before_dups = store.health.duplicate_count

    payload = TracePayload(
        trace_id="trc_dup_test_001",
        team_id="team-dup",
        api_key_id="key_xyz",
        provider="gemini",
        model="gemini-2.5-flash",
    )
    entry = {"payload": json.dumps(payload.model_dump(mode="json"))}

    assert await process_stream_entry(entry) is True
    assert await process_stream_entry(entry) is False
    assert store.health.processed_count == before_processed + 1
    assert store.health.duplicate_count == before_dups + 1


def test_metrics_calculations_team_isolation_and_retention() -> None:
    store = TraceStore()
    store.persist(
        TracePayload(
            trace_id="trc_1",
            team_id="team-a",
            api_key_id="key_a",
            provider="openai",
            model="gpt-4o-mini",
            input_tokens=100,
            output_tokens=50,
            cost_inr=1.5,
            cost_source="provider",
            latency_ms=100.0,
            cache_status="MISS",
        )
    )
    store.persist(
        TracePayload(
            trace_id="trc_2",
            team_id="team-a",
            api_key_id="key_a",
            provider="gemini",
            model="gemini-2.5-flash",
            input_tokens=0,
            output_tokens=0,
            cost_inr=0.0,
            cost_source="estimated",
            latency_ms=20.0,
            cache_status="HIT",
            fallback_events=["openai->gemini"],
        )
    )
    store.persist(
        TracePayload(
            trace_id="trc_3",
            team_id="team-b",
            api_key_id="key_b",
            provider="openai",
            model="gpt-4o-mini",
            input_tokens=200,
            output_tokens=100,
            cost_inr=3.0,
            latency_ms=500.0,
            cache_status="MISS",
            error_status=502,
            created_at=datetime.now(timezone.utc) - timedelta(days=45),
        )
    )

    global_metrics = store.compute_metrics()
    assert global_metrics["total_requests"] == 3
    assert global_metrics["successful_requests"] == 2
    assert global_metrics["error_rate"] == round(1 / 3, 4)
    assert global_metrics["p50_latency_ms"] == 100.0
    assert global_metrics["p95_latency_ms"] == 500.0
    assert global_metrics["spend_by_team"] == {"team-a": 1.5, "team-b": 3.0}
    assert global_metrics["provider_usage"] == {"openai": 2, "gemini": 1}
    assert global_metrics["token_usage"] == {
        "input_tokens": 300,
        "output_tokens": 150,
        "total_tokens": 450,
    }
    assert global_metrics["cache_hit_rate"] == round(1 / 3, 4)
    assert global_metrics["fallback_count"] == 1

    # Team isolation
    team_a_metrics = store.compute_metrics(team_id="team-a")
    assert team_a_metrics["total_requests"] == 2
    assert team_a_metrics["error_rate"] == 0.0
    assert set(team_a_metrics["spend_by_team"].keys()) == {"team-a"}

    # Retention pruning
    removed = store.prune_older_than(retention_days=30)
    assert removed == 1
    assert store.compute_metrics()["total_requests"] == 2
