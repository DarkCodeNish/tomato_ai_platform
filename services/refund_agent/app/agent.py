"""Refund Resolution Agent communicating exclusively with Tomato AI Gateway."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import time
from typing import Any

import httpx

from services.refund_agent.app.orders import (
    REFUND_TOOL_DEFINITIONS,
    MockOrderStore,
    get_order_store,
)

SYSTEM_PROMPT = (
    "You are the Tomato Refund Resolution Agent. "
    "Always look up orders with get_order and verify with check_refund_eligibility. "
    "Explain eligibility clearly. NEVER call initiate_refund without explicit customer confirmation. "
    "Refunds are simulated."
)


@dataclass
class AgentActivityRecord:
    timestamp: str
    session_id: str
    trace_id: str | None
    model: str | None
    latency_ms: float
    prompt_tokens: int
    completion_tokens: int
    cache_status: str | None
    tool_calls_executed: list[str]
    status: str
    error: str | None = None


@dataclass
class RefundSession:
    session_id: str
    messages: list[dict[str, Any]] = field(
        default_factory=lambda: [{"role": "system", "content": SYSTEM_PROMPT}]
    )
    confirmed: bool = False


class RefundResolutionAgent:
    """Multi-step tool-calling agent that calls ONLY POST /v1/chat/completions."""

    def __init__(
        self,
        *,
        gateway_base_url: str = "http://gateway:8000",
        api_key: str = "",
        order_store: MockOrderStore | None = None,
        http_client: httpx.AsyncClient | None = None,
        max_steps: int = 5,
    ) -> None:
        self.gateway_base_url = gateway_base_url.rstrip("/")
        self.api_key = api_key
        self.order_store = order_store or get_order_store()
        self._http_client = http_client
        self.max_steps = max_steps
        self._sessions: dict[str, RefundSession] = {}
        self.activity_log: list[AgentActivityRecord] = []

    def _get_session(self, session_id: str) -> RefundSession:
        if session_id not in self._sessions:
            self._sessions[session_id] = RefundSession(session_id=session_id)
        return self._sessions[session_id]

    def _execute_tool(
        self, name: str, arguments_json: str, *, confirmed: bool
    ) -> dict[str, Any]:
        args = json.loads(arguments_json or "{}")
        order_id = str(args.get("order_id", ""))
        if name == "get_order":
            return self.order_store.get_order(order_id)
        if name == "check_refund_eligibility":
            return self.order_store.check_refund_eligibility(order_id)
        if name == "initiate_refund":
            if not confirmed:
                return {
                    "ok": False,
                    "status": "confirmation_required",
                    "error": "Customer confirmation is required before initiating a refund.",
                    "order_id": order_id,
                }
            reason = str(args.get("reason", "Customer requested refund"))
            return self.order_store.initiate_refund(order_id, reason)
        return {"ok": False, "error": f"unknown_tool:{name}"}

    async def _call_gateway(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str,
        api_key: str,
    ) -> tuple[dict[str, Any], dict[str, str], float]:
        url = f"{self.gateway_base_url}/v1/chat/completions"
        headers = {"Authorization": f"Bearer {api_key}"}
        payload = {
            "model": model,
            "messages": messages,
            "tools": REFUND_TOOL_DEFINITIONS,
        }
        start = time.perf_counter()
        if self._http_client is not None:
            resp = await self._http_client.post(url, headers=headers, json=payload)
        else:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(url, headers=headers, json=payload)
        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
        if resp.status_code >= 400:
            raise RuntimeError(f"Gateway error {resp.status_code}: {resp.text}")
        return resp.json(), dict(resp.headers), latency_ms

    async def handle_message(
        self,
        *,
        session_id: str,
        message: str,
        confirmed: bool | None = None,
        model: str = "auto",
        api_key: str | None = None,
    ) -> dict[str, Any]:
        session = self._get_session(session_id)
        if confirmed is not None:
            session.confirmed = confirmed
        session.messages.append({"role": "user", "content": message})

        key = api_key if api_key is not None else self.api_key
        executed_tools: list[str] = []
        last_trace_id: str | None = None
        last_model: str | None = None
        last_cache: str | None = None
        total_in = 0
        total_out = 0
        total_latency = 0.0

        try:
            for _ in range(self.max_steps):
                body, headers, latency_ms = await self._call_gateway(
                    session.messages, model=model, api_key=key
                )
                last_trace_id = headers.get("x-tomato-trace-id") or headers.get("X-Tomato-Trace-Id")
                last_cache = headers.get("x-tomato-cache") or headers.get("X-Tomato-Cache")
                last_model = body.get("model")
                usage = body.get("usage") or {}
                total_in += int(usage.get("prompt_tokens", 0))
                total_out += int(usage.get("completion_tokens", 0))
                total_latency += latency_ms

                assistant_msg = body["choices"][0]["message"]
                tool_calls = assistant_msg.get("tool_calls") or []
                if not tool_calls:
                    reply = assistant_msg.get("content") or ""
                    session.messages.append({"role": "assistant", "content": reply})
                    self.activity_log.append(
                        AgentActivityRecord(
                            timestamp=datetime.now(timezone.utc).isoformat(),
                            session_id=session_id,
                            trace_id=last_trace_id,
                            model=last_model,
                            latency_ms=round(total_latency, 2),
                            prompt_tokens=total_in,
                            completion_tokens=total_out,
                            cache_status=last_cache,
                            tool_calls_executed=executed_tools,
                            status="ok",
                        )
                    )
                    return {
                        "session_id": session_id,
                        "reply": reply,
                        "trace_id": last_trace_id,
                        "model": last_model,
                        "tools_executed": executed_tools,
                        "usage": {
                            "prompt_tokens": total_in,
                            "completion_tokens": total_out,
                        },
                        "latency_ms": round(total_latency, 2),
                        "status": "ok",
                    }

                session.messages.append(assistant_msg)
                for tc in tool_calls:
                    fn_name = tc["function"]["name"]
                    fn_args = tc["function"].get("arguments", "{}")
                    tool_result = self._execute_tool(
                        fn_name, fn_args, confirmed=session.confirmed
                    )
                    executed_tools.append(fn_name)
                    session.messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc["id"],
                            "content": json.dumps(tool_result),
                        }
                    )

            return {
                "session_id": session_id,
                "reply": "I reached the maximum number of steps. Please clarify your order ID.",
                "trace_id": last_trace_id,
                "model": last_model,
                "tools_executed": executed_tools,
                "status": "max_steps_reached",
            }
        except Exception as exc:  # noqa: BLE001
            self.activity_log.append(
                AgentActivityRecord(
                    timestamp=datetime.now(timezone.utc).isoformat(),
                    session_id=session_id,
                    trace_id=last_trace_id,
                    model=last_model,
                    latency_ms=round(total_latency, 2),
                    prompt_tokens=total_in,
                    completion_tokens=total_out,
                    cache_status=last_cache,
                    tool_calls_executed=executed_tools,
                    status="error",
                    error=str(exc),
                )
            )
            return {
                "session_id": session_id,
                "reply": "Sorry, the refund assistant is temporarily unavailable. Please try again shortly.",
                "trace_id": last_trace_id,
                "tools_executed": executed_tools,
                "status": "provider_error",
                "error": str(exc),
            }
