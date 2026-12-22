"""Refund Resolution Agent service entrypoint."""

from dataclasses import asdict
import os
from typing import Any

from pydantic import BaseModel, Field

from services.refund_agent.app.agent import RefundResolutionAgent
from services.refund_agent.app.orders import get_order_store
from shared.health import create_service_app

app = create_service_app(
    service_name="refund-agent",
    title="Tomato AI Platform - Refund Resolution Agent",
)

_agent = RefundResolutionAgent(
    gateway_base_url=os.getenv("GATEWAY_URL", "http://gateway:8000"),
    api_key=os.getenv("REFUND_AGENT_API_KEY", ""),
)


class RefundChatRequest(BaseModel):
    session_id: str = Field(min_length=1)
    message: str = Field(min_length=1)
    confirmed: bool | None = None
    model: str = "auto"
    api_key: str | None = None


@app.get("/v1/refunds/orders", tags=["refunds"])
async def list_mock_orders() -> list[dict[str, Any]]:
    """List realistic mock orders (simulated refunds only)."""
    return get_order_store().list_orders()


@app.post("/v1/refunds/chat", tags=["refunds"])
async def refund_chat(body: RefundChatRequest) -> dict[str, Any]:
    """Send a customer message to the Refund Resolution Agent via the Tomato AI Gateway."""
    return await _agent.handle_message(
        session_id=body.session_id,
        message=body.message,
        confirmed=body.confirmed,
        model=body.model,
        api_key=body.api_key,
    )


@app.get("/v1/refunds/activity", tags=["refunds"])
async def refund_activity() -> list[dict[str, Any]]:
    """Return agent observability activity (trace ID, model, tokens, latency, tools)."""
    return [asdict(rec) for rec in reversed(_agent.activity_log)]
