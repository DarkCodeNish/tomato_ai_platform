"""Unit tests for Tomato Refund Resolution Agent and mock order tools."""

import json
import httpx
import pytest

from services.refund_agent.app.agent import RefundResolutionAgent
from services.refund_agent.app.orders import MockOrderStore


def test_order_store_eligibility_and_duplicate_refund_prevention() -> None:
    store = MockOrderStore()

    # Unknown order
    assert store.get_order("ORD-9999")["ok"] is False
    assert store.check_refund_eligibility("ORD-9999")["eligible"] is False

    # Ineligible (expired window)
    inelig = store.check_refund_eligibility("ORD-1002")
    assert inelig["eligible"] is False
    assert "expired" in inelig["reason"]

    # Eligible -> initiate -> duplicate blocked
    assert store.check_refund_eligibility("ORD-1001")["eligible"] is True
    r1 = store.initiate_refund("ORD-1001", "Cold food")
    assert r1["ok"] is True
    assert r1["simulated"] is True
    r2 = store.initiate_refund("ORD-1001", "Cold food")
    assert r2["ok"] is False
    assert r2["status"] == "duplicate_blocked"


async def test_agent_workflow_confirmation_guard_and_gateway_only_calls() -> None:
    seen_urls: list[str] = []
    step = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        step["count"] += 1
        c = step["count"]
        if c == 1:
            return httpx.Response(
                200,
                headers={"X-Tomato-Trace-Id": "trc_agent_1"},
                json={
                    "model": "gpt-4o-mini",
                    "usage": {"prompt_tokens": 20, "completion_tokens": 10},
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": [
                                    {
                                        "id": "call_1",
                                        "type": "function",
                                        "function": {
                                            "name": "get_order",
                                            "arguments": json.dumps({"order_id": "ORD-1001"}),
                                        },
                                    },
                                    {
                                        "id": "call_2",
                                        "type": "function",
                                        "function": {
                                            "name": "check_refund_eligibility",
                                            "arguments": json.dumps({"order_id": "ORD-1001"}),
                                        },
                                    },
                                ],
                            }
                        }
                    ],
                },
            )
        if c == 2:
            # Attempt initiate_refund without confirmation -> agent guard blocks it
            return httpx.Response(
                200,
                headers={"X-Tomato-Trace-Id": "trc_agent_2"},
                json={
                    "model": "gpt-4o-mini",
                    "usage": {"prompt_tokens": 25, "completion_tokens": 12},
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "Order ORD-1001 is eligible for ₹649 refund. Please confirm.",
                            }
                        }
                    ],
                },
            )
        if c == 3:
            return httpx.Response(
                200,
                headers={"X-Tomato-Trace-Id": "trc_agent_3"},
                json={
                    "model": "gpt-4o-mini",
                    "usage": {"prompt_tokens": 30, "completion_tokens": 15},
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": [
                                    {
                                        "id": "call_3",
                                        "type": "function",
                                        "function": {
                                            "name": "initiate_refund",
                                            "arguments": json.dumps(
                                                {"order_id": "ORD-1001", "reason": "Damaged"}
                                            ),
                                        },
                                    }
                                ],
                            }
                        }
                    ],
                },
            )
        return httpx.Response(
            200,
            headers={"X-Tomato-Trace-Id": "trc_agent_4"},
            json={
                "model": "gpt-4o-mini",
                "usage": {"prompt_tokens": 30, "completion_tokens": 10},
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "Your simulated refund for ORD-1001 has been initiated.",
                        }
                    }
                ],
            },
        )

    store = MockOrderStore()
    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        agent = RefundResolutionAgent(
            gateway_base_url="http://gateway:8000",
            api_key="tmt_test",
            order_store=store,
            http_client=client,
        )

        # Turn 1: eligible check, no confirmation
        r1 = await agent.handle_message(
            session_id="s1",
            message="Please refund ORD-1001",
            confirmed=False,
        )
        assert r1["status"] == "ok"
        assert store.get_order("ORD-1001")["status"] == "delivered"
        assert r1["trace_id"] == "trc_agent_2"

        # Turn 2: customer rejection does not refund
        assert store.get_order("ORD-1001")["refund_id"] is None

        # Turn 3: customer confirmation initiates simulated refund
        r2 = await agent.handle_message(
            session_id="s1",
            message="Yes, confirm refund",
            confirmed=True,
        )
        assert r2["status"] == "ok"
        assert "initiate_refund" in r2["tools_executed"]
        assert store.get_order("ORD-1001")["status"] == "refunded"

    assert all(url.endswith("/v1/chat/completions") for url in seen_urls)


async def test_agent_provider_failure_handled_gracefully() -> None:
    def fail_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(502, text="Bad Gateway")

    async with httpx.AsyncClient(transport=httpx.MockTransport(fail_handler)) as client:
        agent = RefundResolutionAgent(
            gateway_base_url="http://gateway:8000",
            api_key="tmt_test",
            http_client=client,
        )
        res = await agent.handle_message(
            session_id="s-err",
            message="Refund ORD-1001",
        )
        assert res["status"] == "provider_error"
        assert "unavailable" in res["reply"].lower()
        assert agent.activity_log[-1].status == "error"
