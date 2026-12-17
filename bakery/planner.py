"""Daily baking capacity and production schedule planner."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from bakery.config import (
    BAKING_SCHEDULE_ASSUMPTION,
    CAKE_PRODUCTS,
    DAILY_CAKE_CAPACITY_KG,
    PRODUCT_BROWNIE,
    PRODUCT_COOKIE_JAR,
    PRODUCT_CUPCAKE,
    OrderStatus,
)
from bakery.models import Order


@dataclass
class DailyBakingPlan:
    date: str
    cake_orders: list[str]
    total_cake_kg: Decimal
    requested_cake_kg: Decimal
    max_capacity_kg: Decimal
    remaining_cake_capacity_kg: Decimal
    excess_cake_kg: Decimal
    utilization_pct: float
    cupcake_qty: int
    brownie_qty: int
    cookie_jar_qty: int
    capacity_status: str
    capacity_level: str  # "green", "amber", "red"
    accepted_cake_orders: list[str]
    conflict_orders: list[str]
    provisional_orders: list[str]
    suggested_alternatives: dict[str, str] = field(default_factory=dict)
    assumption_note: str = BAKING_SCHEDULE_ASSUMPTION

    def to_dict(self) -> dict:
        return {
            "date": self.date,
            "cake_orders": list(self.cake_orders),
            "total_cake_kg": str(self.total_cake_kg.normalize()),
            "requested_cake_kg": str(self.requested_cake_kg.normalize()),
            "max_capacity_kg": str(self.max_capacity_kg.normalize()),
            "remaining_cake_capacity_kg": str(self.remaining_cake_capacity_kg.normalize()),
            "excess_cake_kg": str(self.excess_cake_kg.normalize()),
            "utilization_pct": self.utilization_pct,
            "cupcake_qty": self.cupcake_qty,
            "brownie_qty": self.brownie_qty,
            "cookie_jar_qty": self.cookie_jar_qty,
            "capacity_status": self.capacity_status,
            "capacity_level": self.capacity_level,
            "accepted_cake_orders": list(self.accepted_cake_orders),
            "conflict_orders": list(self.conflict_orders),
            "provisional_orders": list(self.provisional_orders),
            "suggested_alternatives": dict(self.suggested_alternatives),
            "assumption_note": self.assumption_note,
        }


def _find_alternative_date(
    order: Order,
    confirmed_kg_by_date: dict[str, Decimal],
    search_days: int = 7,
) -> str | None:
    """Suggest earliest future date where capacity and 24-hour notice permit (never auto-applied)."""
    if not order.requested_date:
        return None
    order_cake_kg = sum(
        (i.quantity for i in order.items if i.product in CAKE_PRODUCTS),
        Decimal("0.0"),
    )
    if order_cake_kg <= Decimal("0.0"):
        return None

    base_req = date.fromisoformat(order.requested_date)
    created_day = (
        date.fromisoformat(order.created_at.split()[0])
        if order.created_at
        else base_req - timedelta(days=1)
    )
    earliest_allowed = max(base_req + timedelta(days=1), created_day + timedelta(days=1))

    for offset in range(search_days):
        candidate = (earliest_allowed + timedelta(days=offset)).isoformat()
        used = confirmed_kg_by_date.get(candidate, Decimal("0.0"))
        if used + order_cake_kg <= DAILY_CAKE_CAPACITY_KG:
            return candidate
    return None


def build_baking_plan(orders: list[Order]) -> list[DailyBakingPlan]:
    """Group active orders by requested fulfilment date.

    Explicit assumption: baking happens on the requested fulfilment date.
    Rule 11: Cancelled, rejected, clarification-required and duplicate orders are excluded.
    Rule 14: Capacity conflicts are surfaced without silently changing dates.
    """
    relevant = [
        o
        for o in orders
        if o.requested_date is not None
        and o.status in {OrderStatus.ACCEPTED.value, OrderStatus.NEEDS_CAPACITY_REVIEW.value}
    ]

    confirmed_kg_by_date: dict[str, Decimal] = {}
    for o in relevant:
        if o.status == OrderStatus.ACCEPTED.value and o.requested_date is not None:
            cake_kg = sum(
                (i.quantity for i in o.items if i.product in CAKE_PRODUCTS),
                Decimal("0.0"),
            )
            confirmed_kg_by_date[o.requested_date] = (
                confirmed_kg_by_date.get(o.requested_date, Decimal("0.0")) + cake_kg
            )

    dates = sorted({o.requested_date for o in relevant if o.requested_date is not None})
    plans: list[DailyBakingPlan] = []

    for req_date in dates:
        day_orders = [o for o in relevant if o.requested_date == req_date]
        cake_orders: list[str] = []
        accepted_cake_orders: list[str] = []
        conflict_orders: list[str] = []
        provisional_orders: list[str] = []
        suggested_alternatives: dict[str, str] = {}

        confirmed_cake_kg = Decimal("0.0")
        requested_cake_kg = Decimal("0.0")
        cupcake_qty = 0
        brownie_qty = 0
        cookie_jar_qty = 0

        for order in day_orders:
            order_cake_kg = sum(
                (i.quantity for i in order.items if i.product in CAKE_PRODUCTS),
                Decimal("0.0"),
            )
            requested_cake_kg += order_cake_kg

            if order.status == OrderStatus.NEEDS_CAPACITY_REVIEW.value:
                label = f"{order.order_id} ({order.customer}: {order_cake_kg.normalize()} kg)"
                conflict_orders.append(label)
                alt = _find_alternative_date(order, confirmed_kg_by_date)
                if alt:
                    suggested_alternatives[order.order_id] = alt
                continue

            if not order.notice_verified:
                provisional_orders.append(f"{order.order_id} ({order.customer})")

            confirmed_cake_kg += order_cake_kg
            for item in order.items:
                if item.product in CAKE_PRODUCTS:
                    eggless_tag = " eggless" if item.eggless else ""
                    desc = f"{order.order_id} {order.customer}: {item.quantity.normalize()} kg {item.product}{eggless_tag}"
                    cake_orders.append(desc)
                    accepted_cake_orders.append(desc)
                elif item.product == PRODUCT_CUPCAKE:
                    cupcake_qty += int(item.quantity)
                elif item.product == PRODUCT_BROWNIE:
                    brownie_qty += int(item.quantity)
                elif item.product == PRODUCT_COOKIE_JAR:
                    cookie_jar_qty += int(item.quantity)

        remaining = DAILY_CAKE_CAPACITY_KG - confirmed_cake_kg
        excess = max(Decimal("0.0"), requested_cake_kg - DAILY_CAKE_CAPACITY_KG)
        util_pct = round(
            float((requested_cake_kg / DAILY_CAKE_CAPACITY_KG) * Decimal("100")),
            1,
        )

        if conflict_orders or requested_cake_kg > DAILY_CAKE_CAPACITY_KG:
            capacity_status = (
                f"Exceeds capacity ({requested_cake_kg.normalize()} kg requested vs "
                f"{DAILY_CAKE_CAPACITY_KG.normalize()} kg limit; excess {excess.normalize()} kg)"
            )
            capacity_level = "red"
        elif confirmed_cake_kg == DAILY_CAKE_CAPACITY_KG:
            capacity_status = "At full capacity (4/4 kg)"
            capacity_level = "amber"
        else:
            capacity_status = "Within capacity"
            capacity_level = "green"

        plans.append(
            DailyBakingPlan(
                date=req_date,
                cake_orders=cake_orders,
                total_cake_kg=confirmed_cake_kg,
                requested_cake_kg=requested_cake_kg,
                max_capacity_kg=DAILY_CAKE_CAPACITY_KG,
                remaining_cake_capacity_kg=remaining,
                excess_cake_kg=excess,
                utilization_pct=util_pct,
                cupcake_qty=cupcake_qty,
                brownie_qty=brownie_qty,
                cookie_jar_qty=cookie_jar_qty,
                capacity_status=capacity_status,
                capacity_level=capacity_level,
                accepted_cake_orders=accepted_cake_orders,
                conflict_orders=conflict_orders,
                provisional_orders=provisional_orders,
                suggested_alternatives=suggested_alternatives,
            )
        )

    return plans


def summarize_production(plans: list[DailyBakingPlan]) -> dict[str, Decimal | int]:
    """Compute total confirmed production across all scheduled dates."""
    total_cake_kg = sum((p.total_cake_kg for p in plans), Decimal("0.0"))
    total_cupcakes = sum(p.cupcake_qty for p in plans)
    total_brownies = sum(p.brownie_qty for p in plans)
    total_cookie_jars = sum(p.cookie_jar_qty for p in plans)
    return {
        "total_cake_kg": total_cake_kg,
        "total_cupcakes": total_cupcakes,
        "total_brownies": total_brownies,
        "total_cookie_jars": total_cookie_jars,
    }
