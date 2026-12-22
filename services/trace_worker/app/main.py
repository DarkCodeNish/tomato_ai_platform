"""Async Trace Worker service consuming events from Redis Streams."""

import asyncio
import contextlib
import json
import logging
from contextlib import asynccontextmanager
from typing import Any, AsyncGenerator

from fastapi import FastAPI, Query

from shared.config import get_settings
from shared.database import close_database
from shared.health import HealthResponse, ReadinessResponse, create_service_app
from shared.redis_client import (
    close_redis,
    ensure_stream_group,
    get_redis_client,
)
from shared.tracing import TracePayload, get_trace_store

logger = logging.getLogger("trace-worker")


async def process_stream_entry(fields: dict[str, Any]) -> bool:
    """Validate and idempotently persist a single Redis Stream trace entry."""
    store = get_trace_store()
    try:
        raw = fields.get("payload")
        if raw is None:
            raise ValueError("Missing 'payload' field in stream entry.")
        payload = TracePayload.model_validate(json.loads(raw))
        return store.persist(payload)
    except Exception as exc:  # noqa: BLE001
        store.health.persistence_failures += 1
        logger.error("Failed to persist trace entry: %s", exc)
        return False


async def consume_trace_stream(stop_event: asyncio.Event) -> None:
    """Continuously read trace events from Redis Streams."""
    settings = get_settings()
    stream_key = settings.trace_stream_key
    group_name = settings.trace_consumer_group
    consumer_name = "trace-worker-1"

    try:
        await ensure_stream_group(stream_key, group_name)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not initialize Redis stream group: %s", exc)
        return

    client = get_redis_client()
    store = get_trace_store()
    while not stop_event.is_set():
        try:
            messages = await client.xreadgroup(
                groupname=group_name,
                consumername=consumer_name,
                streams={stream_key: ">"},
                count=50,
                block=1000,
            )
            for _stream, entries in messages:
                store.health.worker_lag = len(entries)
                for msg_id, fields in entries:
                    await process_stream_entry(fields)
                    await client.xack(stream_key, group_name, msg_id)
                store.health.worker_lag = 0
        except asyncio.CancelledError:
            break
        except Exception as exc:  # noqa: BLE001
            store.health.queue_failures += 1
            logger.error("Trace stream consumer error: %s", exc)
            await asyncio.sleep(1.0)


def build_app() -> FastAPI:
    """Build Trace Worker FastAPI app with background stream consumer and observability APIs."""
    base_app = create_service_app(
        service_name="trace-worker",
        title="Tomato AI Platform - Async Trace Worker",
    )

    @asynccontextmanager
    async def worker_lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
        stop_event = asyncio.Event()
        task = asyncio.create_task(consume_trace_stream(stop_event))
        try:
            yield
        finally:
            stop_event.set()
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            await close_database()
            await close_redis()

    base_app.router.lifespan_context = worker_lifespan

    @base_app.get("/v1/traces", tags=["traces"])
    async def list_traces(
        team_id: str | None = Query(default=None),
        limit: int = Query(default=100, gt=0, le=500),
    ) -> list[dict[str, Any]]:
        return [
            t.model_dump(mode="json")
            for t in get_trace_store().list_traces(team_id=team_id, limit=limit)
        ]

    @base_app.get("/v1/traces/metrics", tags=["traces"])
    async def get_trace_metrics(team_id: str | None = Query(default=None)) -> dict[str, Any]:
        return get_trace_store().compute_metrics(team_id=team_id)

    @base_app.get("/v1/traces/worker-health", tags=["traces"])
    async def get_worker_health() -> dict[str, int]:
        h = get_trace_store().health
        return {
            "queue_failures": h.queue_failures,
            "persistence_failures": h.persistence_failures,
            "processed_count": h.processed_count,
            "duplicate_count": h.duplicate_count,
            "worker_lag": h.worker_lag,
        }

    @base_app.post("/v1/traces/retention/prune", tags=["traces"])
    async def prune_traces(retention_days: int = Query(default=30, gt=0)) -> dict[str, int]:
        removed = get_trace_store().prune_older_than(retention_days)
        return {"removed": removed}

    return base_app


app = build_app()

__all__ = ["app", "HealthResponse", "ReadinessResponse"]
