"""Before-and-after state comparison summary for live message batches."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from bakery.billing import summarize_revenue
from bakery.config import OrderStatus
from bakery.engine import BakeryEngine
from bakery.planner import build_baking_plan, summarize_production
from bakery.replies import CustomerReply


def compute_before_after_summary(
    before_engine: BakeryEngine,
    after_engine: BakeryEngine,
    before_replies: list[CustomerReply],
    after_replies: list[CustomerReply],
    reason: str = "New WhatsApp message batch processed",
) -> list[dict[str, Any]]:
    """Compute a structured before-and-after comparison table."""
    b_rev = summarize_revenue(before_engine.orders)
    a_rev = summarize_revenue(after_engine.orders)

    b_plans = build_baking_plan(before_engine.orders)
    a_plans = build_baking_plan(after_engine.orders)
    b_prod = summarize_production(b_plans)
    a_prod = summarize_production(a_plans)

    b_accepted = int(b_rev["active_order_count"])
    a_accepted = int(a_rev["active_order_count"])

    b_cancelled = sum(1 for o in before_engine.orders if o.status == OrderStatus.CANCELLED.value)
    a_cancelled = sum(1 for o in after_engine.orders if o.status == OrderStatus.CANCELLED.value)

    b_conflicts = sum(len(p.conflict_orders) for p in b_plans)
    a_conflicts = sum(len(p.conflict_orders) for p in a_plans)

    b_pending = sum(1 for r in before_replies if r.status == "Pending")
    a_pending = sum(1 for r in after_replies if r.status == "Pending")

    def _diff_int(before: int, after: int) -> str:
        delta = after - before
        return f"+{delta}" if delta > 0 else str(delta)

    def _diff_rs(before: Decimal, after: Decimal) -> str:
        delta = after - before
        sign = "+" if delta > 0 else ("-" if delta < 0 else "")
        return f"{sign}Rs {abs(delta):,.2f}"

    def _diff_kg(before: Decimal, after: Decimal) -> str:
        delta = after - before
        sign = "+" if delta > 0 else ("-" if delta < 0 else "")
        return f"{sign}{abs(delta).normalize()} kg"

    return [
        {
            "Metric": "Accepted orders",
            "Previous Value": str(b_accepted),
            "Updated Value": str(a_accepted),
            "Difference": _diff_int(b_accepted, a_accepted),
            "Reason for Change": reason,
        },
        {
            "Metric": "Cancelled orders",
            "Previous Value": str(b_cancelled),
            "Updated Value": str(a_cancelled),
            "Difference": _diff_int(b_cancelled, a_cancelled),
            "Reason for Change": reason,
        },
        {
            "Metric": "Booked revenue (INR)",
            "Previous Value": f"Rs {b_rev['active_revenue']:,.2f}",
            "Updated Value": f"Rs {a_rev['active_revenue']:,.2f}",
            "Difference": _diff_rs(b_rev["active_revenue"], a_rev["active_revenue"]),
            "Reason for Change": reason,
        },
        {
            "Metric": "Payments received (INR)",
            "Previous Value": f"Rs {b_rev['total_collected']:,.2f}",
            "Updated Value": f"Rs {a_rev['total_collected']:,.2f}",
            "Difference": _diff_rs(b_rev["total_collected"], a_rev["total_collected"]),
            "Reason for Change": reason,
        },
        {
            "Metric": "Outstanding dues (INR)",
            "Previous Value": f"Rs {b_rev['total_outstanding']:,.2f}",
            "Updated Value": f"Rs {a_rev['total_outstanding']:,.2f}",
            "Difference": _diff_rs(b_rev["total_outstanding"], a_rev["total_outstanding"]),
            "Reason for Change": reason,
        },
        {
            "Metric": "Total cake production (kg)",
            "Previous Value": f"{Decimal(b_prod['total_cake_kg']).normalize()} kg",
            "Updated Value": f"{Decimal(a_prod['total_cake_kg']).normalize()} kg",
            "Difference": _diff_kg(Decimal(b_prod["total_cake_kg"]), Decimal(a_prod["total_cake_kg"])),
            "Reason for Change": reason,
        },
        {
            "Metric": "Capacity conflicts",
            "Previous Value": str(b_conflicts),
            "Updated Value": str(a_conflicts),
            "Difference": _diff_int(b_conflicts, a_conflicts),
            "Reason for Change": reason,
        },
        {
            "Metric": "Pending replies",
            "Previous Value": str(b_pending),
            "Updated Value": str(a_pending),
            "Difference": _diff_int(b_pending, a_pending),
            "Reason for Change": reason,
        },
    ]
