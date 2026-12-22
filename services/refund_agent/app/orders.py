"""Mock orders database and structured refund tools (simulated refunds only)."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

REFUND_WINDOW_DAYS = 7


@dataclass
class OrderRecord:
    order_id: str
    customer_name: str
    item: str
    amount_inr: float
    status: str  # "delivered" | "in_transit" | "cancelled" | "refunded"
    delivered_at: datetime | None = None
    refund_id: str | None = None
    refund_reason: str | None = None


def _seed_orders() -> dict[str, OrderRecord]:
    now = datetime.now(timezone.utc)
    return {
        "ORD-1001": OrderRecord(
            order_id="ORD-1001",
            customer_name="Aarav Mehta",
            item="Paneer Tikka Family Combo",
            amount_inr=649.0,
            status="delivered",
            delivered_at=now - timedelta(days=2),
        ),
        "ORD-1002": OrderRecord(
            order_id="ORD-1002",
            customer_name="Diya Nair",
            item="Masala Dosa Meal Box",
            amount_inr=299.0,
            status="delivered",
            delivered_at=now - timedelta(days=15),
        ),
        "ORD-1003": OrderRecord(
            order_id="ORD-1003",
            customer_name="Kabir Sharma",
            item="Veg Biryani Bucket",
            amount_inr=899.0,
            status="in_transit",
            delivered_at=None,
        ),
        "ORD-1004": OrderRecord(
            order_id="ORD-1004",
            customer_name="Isha Verma",
            item="Chole Bhature Platter",
            amount_inr=249.0,
            status="refunded",
            delivered_at=now - timedelta(days=3),
            refund_id="RFD-SEED-0001",
            refund_reason="Missing item",
        ),
    }


@dataclass
class MockOrderStore:
    """In-memory mock orders database for simulated refund workflows."""

    orders: dict[str, OrderRecord] = field(default_factory=_seed_orders)

    def get_order(self, order_id: str) -> dict[str, Any]:
        order = self.orders.get(order_id.strip().upper())
        if order is None:
            return {"ok": False, "error": "order_not_found", "order_id": order_id}
        return {
            "ok": True,
            "order_id": order.order_id,
            "customer_name": order.customer_name,
            "item": order.item,
            "amount_inr": order.amount_inr,
            "status": order.status,
            "delivered_at": order.delivered_at.isoformat() if order.delivered_at else None,
            "refund_id": order.refund_id,
        }

    def check_refund_eligibility(self, order_id: str) -> dict[str, Any]:
        order = self.orders.get(order_id.strip().upper())
        if order is None:
            return {
                "ok": False,
                "eligible": False,
                "reason": "order_not_found",
                "order_id": order_id,
            }
        if order.status == "refunded" or order.refund_id is not None:
            return {
                "ok": True,
                "eligible": False,
                "reason": "already_refunded",
                "order_id": order.order_id,
                "refund_id": order.refund_id,
            }
        if order.status != "delivered" or order.delivered_at is None:
            return {
                "ok": True,
                "eligible": False,
                "reason": f"order_status_{order.status}",
                "order_id": order.order_id,
            }
        age_days = (datetime.now(timezone.utc) - order.delivered_at).days
        if age_days > REFUND_WINDOW_DAYS:
            return {
                "ok": True,
                "eligible": False,
                "reason": f"refund_window_expired_{age_days}_days",
                "order_id": order.order_id,
            }
        return {
            "ok": True,
            "eligible": True,
            "reason": "within_refund_window",
            "order_id": order.order_id,
            "amount_inr": order.amount_inr,
        }

    def initiate_refund(self, order_id: str, reason: str) -> dict[str, Any]:
        order = self.orders.get(order_id.strip().upper())
        if order is None:
            return {"ok": False, "status": "failed", "error": "order_not_found"}
        if order.status == "refunded" or order.refund_id is not None:
            return {
                "ok": False,
                "status": "duplicate_blocked",
                "error": "already_refunded",
                "order_id": order.order_id,
                "refund_id": order.refund_id,
            }
        eligibility = self.check_refund_eligibility(order.order_id)
        if not eligibility["eligible"]:
            return {
                "ok": False,
                "status": "ineligible",
                "error": eligibility["reason"],
                "order_id": order.order_id,
            }
        order.status = "refunded"
        order.refund_id = f"RFD-{uuid4().hex[:8].upper()}"
        order.refund_reason = reason
        return {
            "ok": True,
            "status": "refund_initiated",
            "simulated": True,
            "order_id": order.order_id,
            "refund_id": order.refund_id,
            "amount_inr": order.amount_inr,
            "reason": reason,
        }

    def list_orders(self) -> list[dict[str, Any]]:
        return [self.get_order(oid) for oid in sorted(self.orders.keys())]


REFUND_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_order",
            "description": "Retrieve order details by order_id.",
            "parameters": {
                "type": "object",
                "properties": {"order_id": {"type": "string"}},
                "required": ["order_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_refund_eligibility",
            "description": "Check whether an order is eligible for a refund.",
            "parameters": {
                "type": "object",
                "properties": {"order_id": {"type": "string"}},
                "required": ["order_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "initiate_refund",
            "description": "Initiate a simulated refund AFTER explicit customer confirmation.",
            "parameters": {
                "type": "object",
                "properties": {
                    "order_id": {"type": "string"},
                    "reason": {"type": "string"},
                },
                "required": ["order_id", "reason"],
            },
        },
    },
]

_default_order_store = MockOrderStore()


def get_order_store() -> MockOrderStore:
    return _default_order_store
