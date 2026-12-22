"""Response normalization into OpenAI Chat Completions format."""

import time
from uuid import uuid4

from services.gateway.app.providers import ProviderResult, ProviderStreamDelta
from services.gateway.app.schemas import (
    ChatCompletionChoice,
    ChatCompletionChunk,
    ChatCompletionResponse,
    ChoiceMessage,
    DeltaMessage,
    StreamChoice,
    UsageInfo,
)


def normalize_completion_response(
    result: ProviderResult,
    *,
    completion_id: str | None = None,
    created: int | None = None,
) -> ChatCompletionResponse:
    """Convert a ProviderResult into an OpenAI-compatible ChatCompletionResponse."""
    cid = completion_id or f"chatcmpl-{uuid4().hex[:24]}"
    ts = created or int(time.time())
    finish_reason = "tool_calls" if result.tool_calls else result.finish_reason

    return ChatCompletionResponse(
        id=cid,
        created=ts,
        model=result.model,
        choices=[
            ChatCompletionChoice(
                index=0,
                message=ChoiceMessage(
                    role="assistant",
                    content=result.content,
                    tool_calls=result.tool_calls,
                ),
                finish_reason=finish_reason,  # type: ignore[arg-type]
            )
        ],
        usage=UsageInfo(
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            total_tokens=result.prompt_tokens + result.completion_tokens,
        ),
    )


def normalize_stream_chunk(
    delta: ProviderStreamDelta,
    *,
    model: str,
    completion_id: str,
    created: int,
) -> ChatCompletionChunk:
    """Convert a ProviderStreamDelta into an OpenAI-compatible ChatCompletionChunk."""
    return ChatCompletionChunk(
        id=completion_id,
        created=created,
        model=model,
        choices=[
            StreamChoice(
                index=0,
                delta=DeltaMessage(
                    role=delta.role,  # type: ignore[arg-type]
                    content=delta.content,
                    tool_calls=delta.tool_calls,
                ),
                finish_reason=delta.finish_reason,  # type: ignore[arg-type]
            )
        ],
    )
