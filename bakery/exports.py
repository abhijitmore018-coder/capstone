"""CSV export helpers for orders, bills, baking plans, replies, and message audits."""

from __future__ import annotations

import pandas as pd

from bakery.billing import calculate_order_bill
from bakery.config import OrderStatus
from bakery.models import EventRecord, Order
from bakery.planner import DailyBakingPlan
from bakery.replies import CustomerReply


def _format_items_text(order: Order) -> str:
    if not order.items:
        return ""
    parts = []
    for item in order.items:
        eggless = " (Eggless)" if item.eggless else ""
        qty = item.quantity.normalize()
        unit = f" {item.unit}" if item.unit == "kg" else ""
        parts.append(f"{qty}{unit} {item.product}{eggless}")
    return ", ".join(parts)


def orders_to_csv(orders: list[Order]) -> str:
    cols = [
        "Order ID",
        "Customer",
        "Items",
        "Requested Date",
        "Requested Time",
        "Fulfilment Type",
        "Delivery Location",
        "Status",
        "24h Notice Verified",
        "Notes",
        "Source Messages",
    ]
    rows = [
        {
            "Order ID": o.order_id,
            "Customer": o.customer,
            "Items": _format_items_text(o),
            "Requested Date": o.requested_date or "",
            "Requested Time": o.requested_time or "Unknown",
            "Fulfilment Type": o.fulfilment_type or "",
            "Delivery Location": o.delivery_address or "",
            "Status": o.status,
            "24h Notice Verified": "Yes" if o.notice_verified else "No (Confirm time)",
            "Notes": " | ".join(o.clarification_notes),
            "Source Messages": ", ".join(o.source_message_ids),
        }
        for o in orders
    ]
    return pd.DataFrame(rows, columns=cols).to_csv(index=False)


def bills_to_csv(orders: list[Order]) -> str:
    cols = [
        "Order ID",
        "Customer",
        "Product Subtotal (INR)",
        "Discount (INR)",
        "Discounted Subtotal (INR)",
        "Delivery Fee (INR)",
        "Final Bill (INR)",
        "Verified Payments (INR)",
        "Customer-Reported Payments (INR)",
        "Paid Amount (INR)",
        "Outstanding Balance (INR)",
    ]
    rows = []
    for o in orders:
        if o.status != OrderStatus.ACCEPTED.value:
            continue
        bill = calculate_order_bill(o)
        rows.append(
            {
                "Order ID": o.order_id,
                "Customer": o.customer,
                "Product Subtotal (INR)": str(bill.item_subtotal),
                "Discount (INR)": str(bill.discount_amount),
                "Discounted Subtotal (INR)": str(bill.discounted_subtotal),
                "Delivery Fee (INR)": str(bill.delivery_fee),
                "Final Bill (INR)": str(bill.final_bill),
                "Verified Payments (INR)": str(bill.verified_paid),
                "Customer-Reported Payments (INR)": str(bill.reported_paid),
                "Paid Amount (INR)": str(bill.total_paid),
                "Outstanding Balance (INR)": str(bill.outstanding),
            }
        )
    return pd.DataFrame(rows, columns=cols).to_csv(index=False)


def baking_plan_to_csv(plans: list[DailyBakingPlan]) -> str:
    cols = [
        "Date",
        "Cake Orders",
        "Total Cake Weight (kg)",
        "Maximum Capacity (kg)",
        "Remaining Capacity (kg)",
        "Utilization (%)",
        "Cupcakes",
        "Brownies",
        "Cookie Jars",
        "Capacity Status",
        "Conflict Orders",
    ]
    rows = [
        {
            "Date": p.date,
            "Cake Orders": " | ".join(p.cake_orders),
            "Total Cake Weight (kg)": str(p.total_cake_kg.normalize()),
            "Maximum Capacity (kg)": str(p.max_capacity_kg.normalize()),
            "Remaining Capacity (kg)": str(p.remaining_cake_capacity_kg.normalize()),
            "Utilization (%)": p.utilization_pct,
            "Cupcakes": p.cupcake_qty,
            "Brownies": p.brownie_qty,
            "Cookie Jars": p.cookie_jar_qty,
            "Capacity Status": p.capacity_status,
            "Conflict Orders": " | ".join(p.conflict_orders),
        }
        for p in plans
    ]
    return pd.DataFrame(rows, columns=cols).to_csv(index=False)


def replies_to_csv(replies: list[CustomerReply]) -> str:
    cols = [
        "Reply ID",
        "Customer",
        "Order ID",
        "Reason",
        "Priority",
        "Status",
        "Suggested Message",
    ]
    rows = [
        {
            "Reply ID": r.reply_id,
            "Customer": r.customer,
            "Order ID": r.order_id or "",
            "Reason": r.category,
            "Priority": r.priority,
            "Status": r.status,
            "Suggested Message": r.draft_text,
        }
        for r in replies
    ]
    return pd.DataFrame(rows, columns=cols).to_csv(index=False)


def message_audit_to_csv(events: list[EventRecord]) -> str:
    cols = [
        "Event ID",
        "Message ID",
        "Received Timestamp",
        "Customer",
        "Original Message",
        "Extracted Intent",
        "Extraction Source",
        "Affected Order",
        "Processing Result",
        "Duplicate or Validation Reason",
    ]
    rows = [
        {
            "Event ID": e.event_id,
            "Message ID": e.message_id,
            "Received Timestamp": e.timestamp,
            "Customer": e.customer,
            "Original Message": e.details.get("original_text", ""),
            "Extracted Intent": e.event_type,
            "Extraction Source": e.details.get("extraction_source", "deterministic"),
            "Affected Order": e.order_id or "",
            "Processing Result": e.summary,
            "Duplicate or Validation Reason": e.details.get("validation_reason", ""),
        }
        for e in events
    ]
    return pd.DataFrame(rows, columns=cols).to_csv(index=False)
