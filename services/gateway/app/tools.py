"""Tool/function calling helpers for OpenAI-compatible payloads."""

from typing import Any
from services.gateway.app.schemas import FunctionCall, ToolCall, ToolDefinition


def serialize_tools(tools: list[ToolDefinition] | None) -> list[dict[str, Any]] | None:
    """Serialize ToolDefinition models into plain dicts for provider adapters."""
    if not tools:
        return None
    return [tool.model_dump() for tool in tools]


def normalize_tool_calls(raw_calls: list[dict[str, Any]] | None) -> list[ToolCall] | None:
    """Normalize raw provider tool call dicts into OpenAI-compatible ToolCall models."""
    if not raw_calls:
        return None
    normalized: list[ToolCall] = []
    for idx, call in enumerate(raw_calls):
        fn = call.get("function", {})
        normalized.append(
            ToolCall(
                id=str(call.get("id") or f"call_{idx}"),
                type="function",
                function=FunctionCall(
                    name=str(fn.get("name", "")),
                    arguments=str(fn.get("arguments", "{}")),
                ),
            )
        )
    return normalized
