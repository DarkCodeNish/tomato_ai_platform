"""Asynchronous PII-safe tracing, Redis Streams publisher, and real metrics aggregation."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import math
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from shared.config import get_settings
from shared.redis_client import publish_stream_event

logger = logging.getLogger("tracing")


def safe_api_key_id(raw_key: str) -> str:
    """Derive a non-reversible key identifier; never return or store the raw key."""
    digest = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:12]
    return f"key_{digest}"


def generate_trace_id() -> str:
    return f"trc_{uuid4().hex}"


def generate_request_id() -> str:
    return f"req_{uuid4().hex[:20]}"


class TracePayload(BaseModel):
    """PII-safe trace payload containing no raw API keys or raw prompt content."""

    trace_id: str = Field(default_factory=generate_trace_id)
    request_id: str = Field(default_factory=generate_request_id)
    team_id: str
    api_key_id: str
    selected_route: str = "auto"
    provider: str = ""
    model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    cost_inr: float = 0.0
    cost_source: Literal["provider", "estimated"] = "estimated"
    latency_ms: float = 0.0
    cache_status: Literal["HIT", "MISS", "BYPASS"] = "MISS"
    fallback_events: list[str] = Field(default_factory=list)
    retry_count: int = 0
    error_status: int | None = None
    prompt_version: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 2)


@dataclass
class WorkerHealthMetrics:
    """Operational telemetry for queue and persistence reliability."""

    queue_failures: int = 0
    persistence_failures: int = 0
    processed_count: int = 0
    duplicate_count: int = 0
    worker_lag: int = 0


class TraceStore:
    """Idempotent trace store with team isolation, retention pruning, and live metrics."""

    def __init__(self) -> None:
        self._by_trace_id: dict[str, TracePayload] = {}
        self.health = WorkerHealthMetrics()

    def persist(self, trace: TracePayload) -> bool:
        """Persist a trace idempotently. Returns False if trace_id already exists."""
        if trace.trace_id in self._by_trace_id:
            self.health.duplicate_count += 1
            return False
        self._by_trace_id[trace.trace_id] = trace
        self.health.processed_count += 1
        return True

    def list_traces(self, *, team_id: str | None = None, limit: int = 100) -> list[TracePayload]:
        items = list(self._by_trace_id.values())
        if team_id is not None:
            items = [t for t in items if t.team_id == team_id]
        items.sort(key=lambda t: t.created_at, reverse=True)
        return items[:limit]

    def prune_older_than(self, retention_days: int) -> int:
        cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
        expired = [tid for tid, t in self._by_trace_id.items() if t.created_at < cutoff]
        for tid in expired:
            self._by_trace_id.pop(tid, None)
        return len(expired)

    def compute_metrics(self, *, team_id: str | None = None) -> dict[str, Any]:
        traces = list(self._by_trace_id.values())
        if team_id is not None:
            traces = [t for t in traces if t.team_id == team_id]

        total = len(traces)
        successful = sum(1 for t in traces if t.error_status is None or t.error_status < 400)
        errors = total - successful
        latencies = [t.latency_ms for t in traces]

        spend_by_team: dict[str, float] = defaultdict(float)
        provider_usage: dict[str, int] = defaultdict(int)
        input_tokens = 0
        output_tokens = 0
        cache_hits = 0
        cache_lookups = 0
        fallback_count = 0

        for t in traces:
            spend_by_team[t.team_id] += t.cost_inr
            if t.provider:
                provider_usage[t.provider] += 1
            input_tokens += t.input_tokens
            output_tokens += t.output_tokens
            if t.cache_status in ("HIT", "MISS"):
                cache_lookups += 1
                if t.cache_status == "HIT":
                    cache_hits += 1
            fallback_count += len(t.fallback_events)

        return {
            "total_requests": total,
            "successful_requests": successful,
            "error_rate": round((errors / total), 4) if total else 0.0,
            "p50_latency_ms": _percentile(latencies, 50),
            "p95_latency_ms": _percentile(latencies, 95),
            "spend_by_team": {k: round(v, 6) for k, v in spend_by_team.items()},
            "provider_usage": dict(provider_usage),
            "token_usage": {
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "total_tokens": input_tokens + output_tokens,
            },
            "cache_hit_rate": round((cache_hits / cache_lookups), 4) if cache_lookups else 0.0,
            "fallback_count": fallback_count,
        }


_default_trace_store = TraceStore()


def get_trace_store() -> TraceStore:
    return _default_trace_store


async def publish_trace_nonblocking(payload: TracePayload) -> bool:
    """Publish a trace to Redis Streams without ever failing the gateway request."""
    settings = get_settings()
    try:
        serialized = {"payload": json.dumps(payload.model_dump(mode="json"))}
        await publish_stream_event(settings.trace_stream_key, serialized)
        return True
    except Exception as exc:  # noqa: BLE001
        get_trace_store().health.queue_failures += 1
        logger.warning("Trace stream enqueue failed (non-blocking): %s", exc)
        return False
