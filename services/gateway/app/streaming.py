"""Server-Sent Events (SSE) streaming helpers."""

import asyncio
import json
import time
from collections.abc import AsyncIterator
from uuid import uuid4

from services.gateway.app.errors import GatewayError, GatewayTimeoutError, ProviderError
from services.gateway.app.normalizer import normalize_stream_chunk
from services.gateway.app.providers import ProviderStreamDelta
from services.gateway.app.schemas import ChatCompletionChunk


def format_sse_data(payload: dict | str) -> str:
    """Format a single SSE data frame."""
    data_str = payload if isinstance(payload, str) else json.dumps(payload)
    return f"data: {data_str}\n\n"


def format_sse_chunk(chunk: ChatCompletionChunk) -> str:
    """Serialize a ChatCompletionChunk as an SSE event."""
    return format_sse_data(chunk.model_dump(exclude_none=True))


def format_sse_done() -> str:
    """Return the OpenAI-standard SSE stream termination frame."""
    return "data: [DONE]\n\n"


async def stream_provider_events(
    deltas: AsyncIterator[ProviderStreamDelta],
    *,
    model: str,
    timeout_seconds: float,
) -> AsyncIterator[str]:
    """Wrap a provider delta stream into valid SSE frames with timeout & error handling."""
    completion_id = f"chatcmpl-{uuid4().hex[:24]}"
    created = int(time.time())

    try:
        async with asyncio.timeout(timeout_seconds):
            async for delta in deltas:
                chunk = normalize_stream_chunk(
                    delta,
                    model=model,
                    completion_id=completion_id,
                    created=created,
                )
                yield format_sse_chunk(chunk)
        yield format_sse_done()
    except TimeoutError:
        err = GatewayTimeoutError(timeout_seconds)
        yield format_sse_data({"error": {"message": err.message, "type": err.error_type, "code": err.code}})
        yield format_sse_done()
    except GatewayError as exc:
        yield format_sse_data({"error": {"message": exc.message, "type": exc.error_type, "code": exc.code}})
        yield format_sse_done()
    except Exception as exc:  # noqa: BLE001
        err = ProviderError(str(exc))
        yield format_sse_data({"error": {"message": err.message, "type": err.error_type, "code": err.code}})
        yield format_sse_done()
