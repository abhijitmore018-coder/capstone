"""Meera's Bakery OS — Modern Bakery SaaS Dashboard."""

from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pandas as pd
import streamlit as st

import bakery.storage as storage
from bakery.billing import calculate_order_bill, summarize_revenue
from bakery.config import (
    BAKING_SCHEDULE_ASSUMPTION,
    DAILY_CAKE_CAPACITY_KG,
    PRODUCT_BROWNIE,
    PRODUCT_CHOCOLATE_TRUFFLE,
    PRODUCT_COOKIE_JAR,
    PRODUCT_CUPCAKE,
    PRODUCT_RED_VELVET,
    EventType,
    OrderStatus,
)
from bakery.diff import compute_before_after_summary
from bakery.engine import merge_messages, process_messages
from bakery.exports import (
    baking_plan_to_csv,
    bills_to_csv,
    message_audit_to_csv,
    orders_to_csv,
    replies_to_csv,
)
from bakery.extractor import extract_message, validate_structured_payload
from bakery.models import Message
from bakery.parser import parse_raw_whatsapp_lines
from bakery.planner import build_baking_plan, summarize_production
from bakery.replies import REPLY_DISCLAIMER, generate_replies

st.set_page_config(
    page_title="Meera's Bakery OS",
    page_icon="🧁",
    layout="wide",
    initial_sidebar_state="expanded",
)

CATALOG_PRODUCTS = [
    PRODUCT_CHOCOLATE_TRUFFLE,
    PRODUCT_RED_VELVET,
    PRODUCT_BROWNIE,
    PRODUCT_CUPCAKE,
    PRODUCT_COOKIE_JAR,
]

PREVIEW_EVENT_TYPES = [
    EventType.NEW_ORDER.value,
    EventType.MODIFY_ORDER.value,
    EventType.CANCEL_ORDER.value,
    EventType.PAYMENT.value,
    EventType.INQUIRY.value,
    EventType.REPEAT_ORDER_REQUEST.value,
    EventType.UNKNOWN.value,
]

NAV_PAGES = [
    "Overview",
    "Orders",
    "Bills & Dues",
    "Baking Plan",
    "Customer Replies",
    "Add Messages",
    "Message History",
]

CUSTOM_CSS = """
<style>
.stApp {
    background-color: #FAF7F2;
    color: #2B1B16;
}
[data-testid="stSidebar"] {
    background-color: #F2ECE3;
    border-right: 1px solid #E5D9C8;
}
.bakery-hero {
    padding: 0.9rem 1.25rem;
    background-color: #FFFFFF;
    border: 1px solid #E5D9C8;
    border-left: 6px solid #3D2923;
    border-radius: 10px;
    margin-bottom: 1rem;
}
.bakery-title {
    font-size: 1.7rem;
    font-weight: 700;
    color: #3D2923;
    margin: 0;
    letter-spacing: -0.02em;
}
.bakery-subtitle {
    font-size: 0.92rem;
    color: #6B4F45;
    margin: 0.2rem 0 0 0;
}
.bakery-accent-pill {
    display: inline-block;
    background-color: #F6EDE2;
    color: #3D2923;
    border: 1px solid #C89B6D;
    border-radius: 999px;
    padding: 0.15rem 0.65rem;
    font-size: 0.75rem;
    font-weight: 600;
    margin-top: 0.45rem;
}
.kpi-card {
    background-color: #FFFFFF;
    border: 1px solid #E5D9C8;
    border-top: 3px solid #C89B6D;
    border-radius: 10px;
    padding: 0.85rem 1rem;
}
.kpi-label {
    font-size: 0.75rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: #6B4F45;
    margin-bottom: 0.2rem;
}
.kpi-value {
    font-size: 1.45rem;
    font-weight: 700;
    color: #3D2923;
    font-variant-numeric: tabular-nums;
}
.kpi-sub {
    font-size: 0.74rem;
    color: #82675C;
    margin-top: 0.15rem;
}
.status-pill {
    display: inline-block;
    padding: 0.16rem 0.55rem;
    border-radius: 999px;
    font-size: 0.75rem;
    font-weight: 600;
}
.status-accepted { background: #E6F4EA; color: #1E6B34; border: 1px solid #B7DFC2; }
.status-clarify { background: #FEF3C7; color: #92400E; border: 1px solid #FDE68A; }
.status-capacity { background: #FEF3C7; color: #92400E; border: 1px solid #F59E0B; }
.status-rejected { background: #FEE2E2; color: #991B1B; border: 1px solid #FECACA; }
.status-cancelled { background: #F3E8E5; color: #7F1D1D; border: 1px solid #E2C6BF; }
.cap-bar-wrap {
    width: 100%;
    background-color: #EFE6D8;
    border-radius: 999px;
    height: 12px;
    overflow: hidden;
    margin: 0.35rem 0;
}
.cap-bar-fill {
    height: 100%;
    border-radius: 999px;
}
.cap-green { background-color: #2E7D32; }
.cap-amber { background-color: #D97706; }
.cap-red { background-color: #C62828; }
.section-divider {
    border-top: 1px solid #E5D9C8;
    margin: 1.1rem 0;
}
</style>
"""


def _fmt_rs(value: Decimal) -> str:
    return f"Rs {value:,.2f}"


def _fmt_human_date(iso_date: str | None) -> str:
    if not iso_date:
        return "—"
    try:
        return datetime.fromisoformat(iso_date).strftime("%a, %d %b %Y")
    except ValueError:
        return iso_date


def _fmt_items(order) -> str:
    if not order.items:
        return "—"
    parts = []
    for item in order.items:
        eggless = " (Eggless)" if item.eggless else ""
        qty = item.quantity.normalize()
        unit = f" {item.unit}" if item.unit == "kg" else ""
        parts.append(f"{qty}{unit} {item.product}{eggless}")
    return ", ".join(parts)


def _notice_badge_text(order) -> str:
    if order.status in {OrderStatus.CANCELLED.value, OrderStatus.REJECTED.value}:
        return "N/A"
    if order.status == OrderStatus.NEEDS_CLARIFICATION.value:
        return "Missing Details"
    return "24h Verified" if order.notice_verified else "Provisional (Confirm Time)"


def _status_badge_html(status: str) -> str:
    cls_map = {
        OrderStatus.ACCEPTED.value: "status-accepted",
        OrderStatus.NEEDS_CLARIFICATION.value: "status-clarify",
        OrderStatus.NEEDS_CAPACITY_REVIEW.value: "status-capacity",
        OrderStatus.REJECTED.value: "status-rejected",
        OrderStatus.CANCELLED.value: "status-cancelled",
    }
    css_cls = cls_map.get(status, "status-clarify")
    return f'<span class="status-pill {css_cls}">{status}</span>'


def _style_status_cell(val: str) -> str:
    styles = {
        OrderStatus.ACCEPTED.value: "background-color: #E6F4EA; color: #1E6B34; font-weight: 600;",
        OrderStatus.NEEDS_CLARIFICATION.value: "background-color: #FEF3C7; color: #92400E; font-weight: 600;",
        OrderStatus.NEEDS_CAPACITY_REVIEW.value: "background-color: #FEF3C7; color: #92400E; font-weight: 600;",
        OrderStatus.REJECTED.value: "background-color: #FEE2E2; color: #991B1B; font-weight: 600;",
        OrderStatus.CANCELLED.value: "background-color: #F3E8E5; color: #7F1D1D; font-weight: 600;",
    }
    return styles.get(val, "")


def _init_session_state() -> None:
    if "messages" not in st.session_state:
        if storage.WORKING_MESSAGES_PATH.exists():
            st.session_state.messages = storage.load_messages(storage.WORKING_MESSAGES_PATH)
        else:
            st.session_state.messages = storage.load_messages(storage.DEFAULT_MESSAGES_PATH)
    if "reply_states" not in st.session_state:
        saved = storage.load_state(storage.DEFAULT_STATE_PATH)
        st.session_state.reply_states = (saved or {}).get("reply_states", {})
    if "pending_preview" not in st.session_state:
        st.session_state.pending_preview = []
    if "last_import_notice" not in st.session_state:
        st.session_state.last_import_notice = None


def _stage_preview_messages(incoming: list[Message], use_ai: bool) -> None:
    staged: list[dict[str, Any]] = []
    for idx, msg in enumerate(incoming):
        parsed = extract_message(msg, use_ai=use_ai)
        staged.append(
            {
                "preview_key": f"prv_{idx}_{msg.fingerprint()}",
                "message": msg,
                "parsed_dict": parsed.to_dict(),
            }
        )
    st.session_state.pending_preview = staged


def _render_kpi_cards(revenue: dict[str, Decimal], orders, replies) -> None:
    active_count = int(revenue["active_order_count"])
    provisional_count = sum(
        1 for o in orders if o.status == OrderStatus.ACCEPTED.value and not o.notice_verified
    )
    pending_replies = sum(1 for r in replies if r.status == "Pending")

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.markdown(
        f'<div class="kpi-card"><div class="kpi-label">Active Planned Orders</div>'
        f'<div class="kpi-value">{active_count}</div>'
        f'<div class="kpi-sub">{provisional_count} provisional (time unverified)</div></div>',
        unsafe_allow_html=True,
    )
    c2.markdown(
        f'<div class="kpi-card"><div class="kpi-label">Booked Revenue</div>'
        f'<div class="kpi-value">{_fmt_rs(revenue["active_revenue"])}</div>'
        f'<div class="kpi-sub">Accrued active sales</div></div>',
        unsafe_allow_html=True,
    )
    c3.markdown(
        f'<div class="kpi-card"><div class="kpi-label">Reported Payments</div>'
        f'<div class="kpi-value">{_fmt_rs(revenue["total_reported_paid"])}</div>'
        f'<div class="kpi-sub">Verified bank: {_fmt_rs(revenue["total_verified_paid"])}</div></div>',
        unsafe_allow_html=True,
    )
    c4.markdown(
        f'<div class="kpi-card"><div class="kpi-label">Outstanding Dues</div>'
        f'<div class="kpi-value">{_fmt_rs(revenue["total_outstanding"])}</div>'
        f'<div class="kpi-sub">Booked revenue minus payments</div></div>',
        unsafe_allow_html=True,
    )
    c5.markdown(
        f'<div class="kpi-card"><div class="kpi-label">Pending Replies</div>'
        f'<div class="kpi-value">{pending_replies}</div>'
        f'<div class="kpi-sub">Drafts awaiting Meera</div></div>',
        unsafe_allow_html=True,
    )


def _render_overview_page(orders, events, baking_plan, replies, revenue, messages) -> None:
    st.subheader("Business Overview")
    _render_kpi_cards(revenue, orders, replies)
    st.markdown('<div class="section-divider"></div>', unsafe_allow_html=True)

    col_left, col_right = st.columns([3, 2])

    with col_left:
        st.markdown("### Tomorrow's Baking Plan")
        latest_date = max((m.received_date for m in messages), default="2026-12-16")
        tomorrow_iso = (date.fromisoformat(latest_date) + timedelta(days=1)).isoformat()
        tomorrow_plan = next((p for p in baking_plan if p.date == tomorrow_iso), None)
        if tomorrow_plan is None and baking_plan:
            tomorrow_plan = baking_plan[0]

        if tomorrow_plan:
            fill_cls = {"green": "cap-green", "amber": "cap-amber", "red": "cap-red"}.get(
                tomorrow_plan.capacity_level, "cap-green"
            )
            with st.container(border=True):
                st.markdown(
                    f"**{_fmt_human_date(tomorrow_plan.date)}** (`{tomorrow_plan.date}`) · "
                    f"**{tomorrow_plan.capacity_status}**"
                )
                st.markdown(
                    f'<div class="cap-bar-wrap"><div class="cap-bar-fill {fill_cls}" '
                    f'style="width: {min(tomorrow_plan.utilization_pct, 100.0)}%;"></div></div>',
                    unsafe_allow_html=True,
                )
                st.write(
                    f"**Cake Load:** {tomorrow_plan.total_cake_kg.normalize()} / "
                    f"{tomorrow_plan.max_capacity_kg.normalize()} kg "
                    f"({tomorrow_plan.utilization_pct:.1f}%) · Remaining: "
                    f"{tomorrow_plan.remaining_cake_capacity_kg.normalize()} kg"
                )
                st.write(
                    f"**Cake Orders:** {', '.join(tomorrow_plan.cake_orders) if tomorrow_plan.cake_orders else 'None'}"
                )
                st.write(
                    f"**Other Items:** {tomorrow_plan.brownie_qty} brownies · "
                    f"{tomorrow_plan.cupcake_qty} cupcakes · {tomorrow_plan.cookie_jar_qty} cookie jars"
                )
        else:
            st.info("No baking scheduled for tomorrow yet.")

    with col_right:
        st.markdown("### Action-Required Notifications")
        notifications: list[tuple[str, str]] = []

        for p in baking_plan:
            if p.conflict_orders:
                notifications.append(
                    ("error", f"Capacity conflict on {_fmt_human_date(p.date)}: {', '.join(p.conflict_orders)}")
                )
        if revenue["total_refunds_due"] > Decimal("0.00"):
            notifications.append(
                ("error", f"Refund review required: {_fmt_rs(revenue['total_refunds_due'])} on cancelled/overpaid orders.")
            )
        provisional_orders = [
            o for o in orders if o.status == OrderStatus.ACCEPTED.value and not o.notice_verified
        ]
        if provisional_orders:
            names = ", ".join(f"{o.customer} ({o.order_id})" for o in provisional_orders)
            notifications.append(
                ("warning", f"Provisional next-day orders needing time confirmation for 24h notice: {names}")
            )
        clarify_orders = [o for o in orders if o.status == OrderStatus.NEEDS_CLARIFICATION.value]
        for co in clarify_orders:
            notifications.append(
                ("warning", f"Clarification needed for {co.customer} ({co.order_id}): {'; '.join(co.clarification_notes)}")
            )
        inquiries = [e for e in events if e.event_type == EventType.INQUIRY.value]
        for inq in inquiries:
            notifications.append(
                ("info", f"Customer inquiry from {inq.customer}: \"{inq.details.get('original_text', inq.summary)}\"")
            )
        if revenue["total_reported_paid"] > Decimal("0.00") and revenue["total_verified_paid"] == Decimal("0.00"):
            notifications.append(
                ("info", f"Verify customer-reported payments ({_fmt_rs(revenue['total_reported_paid'])}) against GPay/bank statement.")
            )

        if not notifications:
            st.success("All orders, capacity, and inquiries are clear.")
        else:
            for level, text in notifications:
                if level == "error":
                    st.error(text)
                elif level == "warning":
                    st.warning(text)
                else:
                    st.info(text)


def _render_orders_page(orders, events) -> None:
    st.subheader("Orders Management")

    s_col, f1, f2, f3 = st.columns([2, 1, 1, 1])
    with s_col:
        search_q = st.text_input(
            "Search Orders",
            placeholder="Search customer, order ID, item, or location...",
            key="ord_search",
        ).strip().lower()
    with f1:
        cust_options = ["All"] + sorted({o.customer for o in orders})
        sel_cust = st.selectbox("Customer", cust_options, key="ord_f_cust")
    with f2:
        date_options = ["All"] + sorted({o.requested_date for o in orders if o.requested_date})
        sel_date = st.selectbox("Date", date_options, key="ord_f_date")
    with f3:
        status_options = ["All"] + [s.value for s in OrderStatus]
        sel_status = st.selectbox("Status", status_options, key="ord_f_status")

    filtered = []
    for o in orders:
        if sel_cust != "All" and o.customer != sel_cust:
            continue
        if sel_date != "All" and o.requested_date != sel_date:
            continue
        if sel_status != "All" and o.status != sel_status:
            continue
        if search_q:
            haystack = " ".join(
                [o.order_id, o.customer, _fmt_items(o), o.delivery_address or "", o.status]
            ).lower()
            if search_q not in haystack:
                continue
        filtered.append(o)

    rows = []
    for o in filtered:
        notes_list = list(o.clarification_notes)
        if o.duplicate_message_ids:
            notes_list.append(f"Duplicate message(s) ignored: {', '.join(o.duplicate_message_ids)}")
        rows.append(
            {
                "Order ID": o.order_id,
                "Customer": o.customer,
                "Items": _fmt_items(o),
                "Requested Date": _fmt_human_date(o.requested_date),
                "Fulfilment": (o.fulfilment_type or "—").title(),
                "Delivery Location": o.delivery_address or "—",
                "Status": o.status,
                "24h Notice": _notice_badge_text(o),
                "Order Notes": " | ".join(notes_list) if notes_list else "—",
            }
        )

    if rows:
        df = pd.DataFrame(rows)
        st.dataframe(
            df.style.map(_style_status_cell, subset=["Status"]),
            width="stretch",
            hide_index=True,
        )
    else:
        st.info("No orders match the current search and filters.")

    unresolved_rows = []
    for o in orders:
        if o.status in {OrderStatus.NEEDS_CLARIFICATION.value, OrderStatus.NEEDS_CAPACITY_REVIEW.value}:
            unresolved_rows.append(
                {
                    "Reference": o.order_id,
                    "Customer": o.customer,
                    "Request Type": o.status,
                    "Details": " | ".join(o.clarification_notes) or _fmt_items(o),
                    "Source Message(s)": ", ".join(o.source_message_ids),
                    "Sales Impact": "Excluded from active revenue & baking plan",
                }
            )
    for ev in events:
        if ev.event_type in {EventType.INQUIRY.value, EventType.UNKNOWN.value} or (
            ev.order_id is None and ev.event_type in {EventType.PAYMENT.value, EventType.CANCEL_ORDER.value}
        ):
            unresolved_rows.append(
                {
                    "Reference": ev.event_id,
                    "Customer": ev.customer,
                    "Request Type": ev.event_type.replace("_", " ").title(),
                    "Details": ev.details.get("original_text", ev.summary),
                    "Source Message(s)": ev.message_id,
                    "Sales Impact": "Not a confirmed sale",
                }
            )

    st.markdown("### Unresolved Requests (Clarifications & Inquiries)")
    if unresolved_rows:
        st.dataframe(pd.DataFrame(unresolved_rows), width="stretch", hide_index=True)
    else:
        st.caption("No unresolved clarifications or inquiries.")


def _render_bills_page(orders, revenue: dict[str, Decimal]) -> None:
    st.subheader("Bills & Dues")

    active_orders = [o for o in orders if o.status == OrderStatus.ACCEPTED.value]
    bill_rows = []
    for o in active_orders:
        bill = calculate_order_bill(o)
        bill_rows.append(
            {
                "Order ID": o.order_id,
                "Customer": o.customer,
                "Notice Status": _notice_badge_text(o),
                "Product Subtotal (INR)": float(bill.item_subtotal),
                "Discount (INR)": float(bill.discount_amount),
                "Discounted Subtotal (INR)": float(bill.discounted_subtotal),
                "Delivery Fee (INR)": float(bill.delivery_fee),
                "Final Bill (INR)": float(bill.final_bill),
                "Verified Paid (INR)": float(bill.verified_paid),
                "Reported Paid (INR)": float(bill.reported_paid),
                "Outstanding Balance (INR)": float(bill.outstanding),
            }
        )

    if bill_rows:
        df_bills = pd.DataFrame(bill_rows)
        st.dataframe(
            df_bills.style.format(
                {
                    "Product Subtotal (INR)": "Rs {:,.2f}",
                    "Discount (INR)": "Rs {:,.2f}",
                    "Discounted Subtotal (INR)": "Rs {:,.2f}",
                    "Delivery Fee (INR)": "Rs {:,.2f}",
                    "Final Bill (INR)": "Rs {:,.2f}",
                    "Verified Paid (INR)": "Rs {:,.2f}",
                    "Reported Paid (INR)": "Rs {:,.2f}",
                    "Outstanding Balance (INR)": "Rs {:,.2f}",
                }
            ),
            width="stretch",
            hide_index=True,
        )
    else:
        st.info("No active billable orders.")

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Product Subtotal", _fmt_rs(revenue["total_item_subtotal"]))
    c2.metric("Booked Revenue", _fmt_rs(revenue["active_revenue"]))
    c3.metric("Reported Payments", _fmt_rs(revenue["total_reported_paid"]))
    c4.metric("Bank-Verified Payments", _fmt_rs(revenue["total_verified_paid"]))
    c5.metric("Outstanding Dues", _fmt_rs(revenue["total_outstanding"]))

    st.caption(
        "WhatsApp payment statements (e.g., GPay advance messages) are recorded as Customer-Reported "
        "until verified against Meera's bank/UPI statement."
    )

    col_dl, col_ref = st.columns([1, 2])
    with col_dl:
        st.download_button(
            "Download Bills CSV",
            data=bills_to_csv(orders),
            file_name="meeras_bakery_bills.csv",
            mime="text/csv",
            width="stretch",
        )
    with col_ref:
        if revenue["total_refunds_due"] > Decimal("0.00"):
            st.warning(f"Refund review required: {_fmt_rs(revenue['total_refunds_due'])}")

    with st.expander("Individual Invoice Breakdown", expanded=True):
        for o in orders:
            bill = calculate_order_bill(o)
            badge = _status_badge_html(o.status)
            st.markdown(
                f"**{o.order_id} — {o.customer}** {badge} · Items: {_fmt_items(o)}",
                unsafe_allow_html=True,
            )
            if o.status == OrderStatus.ACCEPTED.value:
                cupcake_note = (
                    f" | Cupcake boxes: {bill.cupcake_boxes} × Rs 270 + {bill.cupcake_singles} × Rs 50"
                    if (bill.cupcake_boxes or bill.cupcake_singles)
                    else ""
                )
                st.caption(
                    f"Notice: {_notice_badge_text(o)} | Subtotal: {_fmt_rs(bill.item_subtotal)} | "
                    f"Discount: {_fmt_rs(bill.discount_amount)} | Delivery: {_fmt_rs(bill.delivery_fee)} | "
                    f"Final Bill: {_fmt_rs(bill.final_bill)} | Verified Paid: {_fmt_rs(bill.verified_paid)} | "
                    f"Reported Paid: {_fmt_rs(bill.reported_paid)} | Outstanding: {_fmt_rs(bill.outstanding)}"
                    f"{cupcake_note}"
                )
            else:
                st.caption(
                    f"Excluded from active revenue ({o.status}). Reported Paid: {_fmt_rs(bill.reported_paid)} | "
                    f"Refund due: {_fmt_rs(bill.refund_due)}"
                )


def _render_baking_page(baking_plan) -> None:
    st.subheader("Daily Baking Plan")
    st.info(
        f"**{BAKING_SCHEDULE_ASSUMPTION}** · Maximum cake capacity: **{DAILY_CAKE_CAPACITY_KG} kg/day** "
        "(only cake weight counts toward the 4 kg limit)."
    )

    conflicts = [p for p in baking_plan if p.conflict_orders]
    if conflicts:
        for c in conflicts:
            alt_text = (
                ", ".join(f"{oid} -> {dt}" for oid, dt in c.suggested_alternatives.items())
                if c.suggested_alternatives
                else ""
            )
            st.error(
                f"⚠️ **Capacity Conflict on {_fmt_human_date(c.date)}** — "
                f"Requested total: **{c.requested_cake_kg.normalize()} kg**, "
                f"Max capacity: **{c.max_capacity_kg.normalize()} kg**, "
                f"Excess weight: **{c.excess_cake_kg.normalize()} kg**.\n\n"
                f"- **Already Accepted:** {', '.join(c.accepted_cake_orders) or 'None'}\n"
                f"- **Requires Meera's Review (not silently rescheduled):** {', '.join(c.conflict_orders)}"
                + (
                    f"\n- **Suggested Alternative Date(s) (capacity & 24h notice permit):** {alt_text}"
                    if alt_text
                    else ""
                )
            )

    provisional_all = [
        f"{p.date}: {', '.join(p.provisional_orders)}"
        for p in baking_plan
        if p.provisional_orders
    ]
    if provisional_all:
        st.warning(
            "⏱️ **Provisional Notice Warning:** Exact delivery/pickup times are missing for "
            f"{'; '.join(provisional_all)}. Confirm fulfilment times to verify full 24-hour notice compliance."
        )

    if not baking_plan:
        st.info("No confirmed or pending-capacity orders scheduled.")
        return

    for p in baking_plan:
        fill_cls = {"green": "cap-green", "amber": "cap-amber", "red": "cap-red"}.get(
            p.capacity_level, "cap-green"
        )
        with st.container(border=True):
            top_l, top_r = st.columns([3, 1])
            with top_l:
                st.markdown(f"**{_fmt_human_date(p.date)}** (`{p.date}`) · **{p.capacity_status}**")
                st.caption(
                    "Cake orders: " + (", ".join(p.cake_orders) if p.cake_orders else "None (non-cake items only)")
                )
            with top_r:
                st.markdown(
                    f"**Cake:** {p.total_cake_kg.normalize()} / {p.max_capacity_kg.normalize()} kg "
                    f"({p.utilization_pct:.1f}%)"
                )
                st.caption(f"Remaining: {p.remaining_cake_capacity_kg.normalize()} kg")

            st.markdown(
                f'<div class="cap-bar-wrap"><div class="cap-bar-fill {fill_cls}" '
                f'style="width: {min(p.utilization_pct, 100.0)}%;"></div></div>',
                unsafe_allow_html=True,
            )
            m1, m2, m3, m4 = st.columns(4)
            m1.write(f"**Cupcakes:** {p.cupcake_qty}")
            m2.write(f"**Brownies:** {p.brownie_qty}")
            m3.write(f"**Cookie jars:** {p.cookie_jar_qty}")
            m4.write("**Conflicts:** " + (", ".join(p.conflict_orders) if p.conflict_orders else "None"))

    prod = summarize_production(baking_plan)
    p1, p2, p3, p4 = st.columns(4)
    p1.metric("Total Cake Production", f"{prod['total_cake_kg'].normalize()} kg")
    p2.metric("Total Cupcakes", str(prod["total_cupcakes"]))
    p3.metric("Total Brownies", str(prod["total_brownies"]))
    p4.metric("Total Cookie Jars", str(prod["total_cookie_jars"]))


def _render_replies_page(replies, engine, messages) -> None:
    st.subheader("Customer Replies")
    st.info(f"ℹ️ {REPLY_DISCLAIMER}")

    f1, f2 = st.columns(2)
    with f1:
        status_filter = st.selectbox("Reply Status", ["All", "Pending", "Handled"], key="rpl_status")
    with f2:
        cats = ["All"] + sorted({r.category for r in replies})
        cat_filter = st.selectbox("Reason", cats, key="rpl_cat")

    visible = [
        r
        for r in replies
        if (status_filter == "All" or r.status == status_filter)
        and (cat_filter == "All" or r.category == cat_filter)
    ]

    if not visible:
        st.info("No reply drafts match these filters.")
        return

    for r in visible:
        status_pill = "🕒 Pending" if r.status == "Pending" else "✅ Handled"
        with st.container(border=True):
            c_left, c_right = st.columns([4, 1])
            with c_left:
                st.markdown(
                    f"**{r.customer}** · `{r.category}` · Priority: **{r.priority}** · "
                    f"Status: **{status_pill}**" + (f" · Order `{r.order_id}`" if r.order_id else "")
                )
                st.code(r.draft_text, language=None)
            with c_right:
                if r.status == "Pending":
                    if st.button("Mark as Handled", key=f"hdl_{r.reply_key}", width="stretch"):
                        st.session_state.reply_states[r.reply_key] = {
                            "status": "Handled",
                            "version_signature": r.version_signature,
                            "draft_text": r.draft_text,
                        }
                        storage.save_state(
                            engine, messages, reply_states=st.session_state.reply_states
                        )
                        st.rerun()
                else:
                    if st.button("Reopen Pending", key=f"opn_{r.reply_key}", width="stretch"):
                        st.session_state.reply_states[r.reply_key] = {
                            "status": "Pending",
                            "version_signature": r.version_signature,
                            "draft_text": r.draft_text,
                        }
                        storage.save_state(
                            engine, messages, reply_states=st.session_state.reply_states
                        )
                        st.rerun()


def _render_add_messages_page(messages: list[Message], use_ai: bool) -> None:
    st.subheader("Add Messages — Preview, Correct & Commit")
    st.caption(
        "Relative dates ('today', 'tomorrow', 'tmrw', 'fri', 'sat') resolve against the selected "
        "**Message Received Date**, not your computer clock."
    )

    c_batch, c_single = st.columns(2)
    with c_batch:
        with st.container(border=True):
            st.markdown("#### Paste Timestamped Messages (Batch or Single)")
            b_date = st.date_input("Message Received Date", value=date(2026, 12, 16), key="add_b_date")
            b_text = st.text_area(
                "WhatsApp lines ('HH:MM Name: text' or 'Name: text')",
                height=140,
                placeholder="17:00 Rohit: Paid 500 advance.\n17:10 Priya: I need 0.5 kg chocolate truffle tomorrow evening, pickup.",
                key="add_b_text",
            )
            if st.button("Preview Extracted Messages", type="primary", width="stretch", key="btn_preview_batch"):
                text = b_text.strip()
                if not text:
                    st.error("Paste at least one message first.")
                else:
                    parsed_lines = parse_raw_whatsapp_lines(
                        text,
                        received_date=b_date.isoformat(),
                        start_index=len(messages) + 1,
                    )
                    if not parsed_lines and ":" in text:
                        cust, body = text.split(":", 1)
                        if cust.strip() and body.strip():
                            parsed_lines = [
                                Message(
                                    message_id=f"MSG-{len(messages) + 1:03d}",
                                    received_date=b_date.isoformat(),
                                    received_time="12:00",
                                    customer=cust.strip(),
                                    original_text=body.strip(),
                                )
                            ]
                    if not parsed_lines:
                        st.error("No valid lines recognized. Use 'HH:MM Name: message' or 'Name: message'.")
                    else:
                        _stage_preview_messages(parsed_lines, use_ai=use_ai)
                        st.rerun()

    with c_single:
        with st.container(border=True):
            st.markdown("#### Structured Single Message Form")
            s_date = st.date_input("Received Date", value=date(2026, 12, 16), key="add_s_date")
            s_time = st.text_input("Received Time (HH:MM)", value="17:00", key="add_s_time")
            s_cust = st.text_input("Customer Name", placeholder="e.g., Priya", key="add_s_cust")
            s_msg = st.text_area(
                "Message Text",
                height=68,
                placeholder="e.g., 1 kg chocolate truffle tomorrow 5pm pickup",
                key="add_s_msg",
            )
            if st.button("Preview Single Message", width="stretch", key="btn_preview_single"):
                if not s_cust.strip() or not s_msg.strip():
                    st.error("Customer name and message text are required.")
                else:
                    _stage_preview_messages(
                        [
                            Message(
                                message_id=f"MSG-{len(messages) + 1:03d}",
                                received_date=s_date.isoformat(),
                                received_time=s_time.strip(),
                                customer=s_cust.strip(),
                                original_text=s_msg.strip(),
                            )
                        ],
                        use_ai=use_ai,
                    )
                    st.rerun()

    if st.session_state.pending_preview:
        st.markdown('<div class="section-divider"></div>', unsafe_allow_html=True)
        st.markdown("### Preview & Manual Correction")
        edited_messages: list[Message] = []
        validation_errors: list[str] = []

        for i, item in enumerate(st.session_state.pending_preview):
            msg: Message = item["message"]
            pdict: dict[str, Any] = item["parsed_dict"]
            pkey = item["preview_key"]

            with st.container(border=True):
                st.markdown(
                    f"**{msg.customer}** (`{msg.received_date} {msg.received_time}`) · "
                    f"Source: `{pdict.get('extraction_source', 'deterministic')}`"
                )
                if pdict.get("fallback_reason"):
                    st.warning(f"Gemini fallback used: {pdict['fallback_reason']}")
                st.caption(f"Original text: {msg.original_text}")

                c1, c2, c3, c4 = st.columns(4)
                with c1:
                    ev_idx = (
                        PREVIEW_EVENT_TYPES.index(pdict["event_type"])
                        if pdict.get("event_type") in PREVIEW_EVENT_TYPES
                        else len(PREVIEW_EVENT_TYPES) - 1
                    )
                    new_etype = st.selectbox("Intent", PREVIEW_EVENT_TYPES, index=ev_idx, key=f"{pkey}_etype")
                with c2:
                    new_date = st.text_input("Requested Date", value=pdict.get("requested_date") or "", key=f"{pkey}_date")
                with c3:
                    new_time = st.text_input("Requested Time", value=pdict.get("requested_time") or "", key=f"{pkey}_time")
                with c4:
                    fulfil_opts = ["", "pickup", "delivery"]
                    cur_f = pdict.get("fulfilment_type") or ""
                    new_fulfil = st.selectbox(
                        "Fulfilment",
                        fulfil_opts,
                        index=fulfil_opts.index(cur_f) if cur_f in fulfil_opts else 0,
                        key=f"{pkey}_fulfil",
                    )

                c5, c6, c7 = st.columns([2, 1, 1])
                with c5:
                    new_addr = st.text_input("Delivery Location", value=pdict.get("delivery_address") or "", key=f"{pkey}_addr")
                with c6:
                    new_pay_amt = st.text_input("Payment (Rs)", value=str(pdict.get("payment_amount") or ""), key=f"{pkey}_pay")
                with c7:
                    new_pay_method = st.text_input("Method", value=str(pdict.get("payment_method") or ""), key=f"{pkey}_method")

                items_json_str = st.text_area(
                    "Extracted Items JSON",
                    value=json.dumps(pdict.get("items") or []),
                    height=68,
                    key=f"{pkey}_items",
                )

                c8, c9, c10 = st.columns(3)
                with c8:
                    mod_opts = [""] + CATALOG_PRODUCTS
                    cur_mp = pdict.get("modify_target_product") or ""
                    new_mod_prod = st.selectbox(
                        "Modify Product",
                        mod_opts,
                        index=mod_opts.index(cur_mp) if cur_mp in mod_opts else 0,
                        key=f"{pkey}_mprod",
                    )
                with c9:
                    new_mod_qty = st.text_input("Modify Quantity", value=str(pdict.get("modify_new_quantity") or ""), key=f"{pkey}_mqty")
                with c10:
                    allow_dup = st.checkbox(
                        "Allow even if duplicate items/date",
                        value=bool(pdict.get("allow_duplicate", False)),
                        key=f"{pkey}_allowdup",
                    )

                try:
                    parsed_items = json.loads(items_json_str) if items_json_str.strip() else []
                    candidate = {
                        "event_type": new_etype,
                        "items": parsed_items,
                        "requested_date": new_date.strip() or None,
                        "requested_time": new_time.strip() or None,
                        "fulfilment_type": new_fulfil or None,
                        "delivery_address": new_addr.strip() or None,
                        "payment_amount": new_pay_amt.strip() or None,
                        "payment_method": new_pay_method.strip() or None,
                        "modify_target_product": new_mod_prod or None,
                        "modify_new_quantity": new_mod_qty.strip() or None,
                        "inquiry_topic": pdict.get("inquiry_topic") or msg.original_text,
                        "ambiguity_reasons": pdict.get("ambiguity_reasons") or [],
                        "allow_duplicate": allow_dup,
                    }
                    validate_structured_payload(candidate, msg)
                    edited_messages.append(
                        Message(
                            message_id=msg.message_id,
                            received_date=msg.received_date,
                            received_time=msg.received_time,
                            customer=msg.customer,
                            original_text=msg.original_text,
                            extracted_override=candidate,
                        )
                    )
                except Exception as exc:
                    validation_errors.append(f"Message #{i + 1} ({msg.customer}): {exc}")

        if validation_errors:
            for err in validation_errors:
                st.error(err)

        b1, b2 = st.columns(2)
        with b1:
            if st.button(
                "Commit Validated Messages",
                type="primary",
                width="stretch",
                disabled=bool(validation_errors),
                key="btn_commit_preview",
            ):
                merged, added, skipped = merge_messages(messages, edited_messages)
                st.session_state.messages = merged
                st.session_state.pending_preview = []
                storage.save_messages(merged, storage.WORKING_MESSAGES_PATH)
                new_engine = process_messages(merged, use_ai=use_ai)
                storage.save_state(
                    new_engine,
                    merged,
                    path=storage.DEFAULT_STATE_PATH,
                    reply_states=st.session_state.reply_states,
                )
                st.session_state.last_import_notice = (
                    f"Committed {len(added)} new message(s); skipped {len(skipped)} duplicate batch message(s)."
                )
                st.rerun()
        with b2:
            if st.button("Discard Preview", width="stretch", key="btn_discard_preview"):
                st.session_state.pending_preview = []
                st.rerun()


def _render_history_page(messages, events, engine, replies) -> None:
    st.subheader("Message History & Audit Trail")
    if not events:
        st.info("No messages processed yet.")
        return

    audit_rows = [
        {
            "Message ID": e.message_id,
            "Received Timestamp": e.timestamp,
            "Customer": e.customer,
            "Original Message": e.details.get("original_text", ""),
            "Extracted Intent": f"{e.event_type} ({e.details.get('extraction_source', 'deterministic')})",
            "Affected Order": e.order_id or "—",
            "Processing Result": e.summary,
            "Duplicate / Validation Reason": e.details.get("validation_reason", "—"),
        }
        for e in events
    ]
    st.dataframe(pd.DataFrame(audit_rows), width="stretch", hide_index=True)

    baseline_msgs = storage.load_messages(storage.DEFAULT_MESSAGES_PATH)
    if len(messages) > len(baseline_msgs):
        st.markdown("### Before-and-After Summary (vs 12-Message Baseline)")
        b_engine = process_messages(baseline_msgs, use_ai=False)
        b_replies = generate_replies(b_engine.orders, b_engine.events)
        diff_rows = compute_before_after_summary(
            b_engine,
            engine,
            b_replies,
            replies,
            reason=f"Processed {len(messages) - len(baseline_msgs)} additional message(s)",
        )
        st.dataframe(pd.DataFrame(diff_rows), width="stretch", hide_index=True)


def main() -> None:
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)
    _init_session_state()

    gemini_configured = bool(os.getenv("GEMINI_API_KEY", "").strip())
    gemini_model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"

    with st.sidebar:
        st.markdown("### 🧁 Meera's Bakery OS")
        st.caption("Bengaluru Home Bakery Operations")

        active_page = st.radio("Navigation", NAV_PAGES, index=0, key="nav_page")

        st.divider()
        if gemini_configured:
            st.success(f"AI Mode: **Gemini AI** (`{gemini_model}`)")
        else:
            st.info("AI Mode: **Local Parser** (offline)")
        use_ai = st.checkbox(
            "Enable Gemini AI extraction",
            value=gemini_configured,
            disabled=not gemini_configured,
            key="sb_use_ai",
        )

        st.divider()
        st.markdown("#### 📂 Dataset Controls")
        if st.button("Load Sample Dataset", width="stretch", key="btn_load_sample"):
            sample_msgs = storage.load_messages(storage.DEFAULT_MESSAGES_PATH)
            merged, added, _ = merge_messages(st.session_state.messages, sample_msgs)
            st.session_state.messages = merged
            storage.save_messages(merged, storage.WORKING_MESSAGES_PATH)
            st.session_state.last_import_notice = f"Loaded sample dataset ({len(added)} new messages added)."
            st.rerun()

        confirm_reset = st.checkbox("Confirm reset to sample dataset", key="chk_confirm_reset")
        if st.button(
            "Reset to Sample Dataset",
            width="stretch",
            disabled=not confirm_reset,
            key="btn_reset_sample",
        ):
            st.session_state.messages = storage.load_messages(storage.DEFAULT_MESSAGES_PATH)
            st.session_state.reply_states = {}
            st.session_state.pending_preview = []
            storage.save_messages(st.session_state.messages, storage.WORKING_MESSAGES_PATH)
            reset_eng = process_messages(st.session_state.messages, use_ai=use_ai)
            storage.save_state(
                reset_eng,
                st.session_state.messages,
                path=storage.DEFAULT_STATE_PATH,
                reply_states={},
            )
            st.session_state.last_import_notice = "Reset complete: original 12 sample messages restored."
            st.rerun()

    messages: list[Message] = st.session_state.messages
    engine = process_messages(messages, use_ai=use_ai)
    state_payload = storage.save_state(
        engine,
        messages,
        path=storage.DEFAULT_STATE_PATH,
        reply_states=st.session_state.reply_states,
    )
    st.session_state.reply_states = state_payload["reply_states"]

    orders = engine.orders
    events = engine.events
    baking_plan = build_baking_plan(orders)
    replies = generate_replies(
        orders,
        events,
        existing_reply_states=st.session_state.reply_states,
    )
    revenue = summarize_revenue(orders)

    with st.sidebar:
        st.divider()
        st.markdown("#### ⬇️ CSV Exports")
        st.download_button(
            "Export Orders CSV",
            data=orders_to_csv(orders),
            file_name="meeras_bakery_orders.csv",
            mime="text/csv",
            width="stretch",
        )
        st.download_button(
            "Export Bills CSV",
            data=bills_to_csv(orders),
            file_name="meeras_bakery_bills.csv",
            mime="text/csv",
            width="stretch",
        )
        st.download_button(
            "Export Baking Plan CSV",
            data=baking_plan_to_csv(baking_plan),
            file_name="meeras_bakery_baking_plan.csv",
            mime="text/csv",
            width="stretch",
        )
        st.download_button(
            "Export Replies CSV",
            data=replies_to_csv(replies),
            file_name="meeras_bakery_replies.csv",
            mime="text/csv",
            width="stretch",
        )
        st.download_button(
            "Export Audit CSV",
            data=message_audit_to_csv(events),
            file_name="meeras_bakery_audit.csv",
            mime="text/csv",
            width="stretch",
        )

    st.markdown(
        """
        <div class="bakery-hero">
            <p class="bakery-title">Meera's Bakery OS</p>
            <p class="bakery-subtitle">From WhatsApp messages to tomorrow's business plan</p>
            <span class="bakery-accent-pill">Deterministic Financial Engine · 4 kg/Day Cake Capacity Guard</span>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if st.session_state.last_import_notice:
        st.success(st.session_state.last_import_notice)
        st.session_state.last_import_notice = None

    if active_page == "Overview":
        _render_overview_page(orders, events, baking_plan, replies, revenue, messages)
    elif active_page == "Orders":
        _render_orders_page(orders, events)
    elif active_page == "Bills & Dues":
        _render_bills_page(orders, revenue)
    elif active_page == "Baking Plan":
        _render_baking_page(baking_plan)
    elif active_page == "Customer Replies":
        _render_replies_page(replies, engine, messages)
    elif active_page == "Add Messages":
        _render_add_messages_page(messages, use_ai=use_ai)
    elif active_page == "Message History":
        _render_history_page(messages, events, engine, replies)


if __name__ == "__main__":
    main()
