"""Consolidated WhatsApp reply draft generator with Pending/Handled state."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Optional

from bakery.billing import calculate_order_bill
from bakery.config import EventType, OrderStatus
from bakery.models import EventRecord, Order

REPLY_DISCLAIMER = (
    "Draft only (not auto-sent). Marked Pending as no historical outgoing WhatsApp log is available."
)

# Canonical reply categories required across workflows
CATEGORY_ORDER_CONFIRMATION = "Order confirmation"
CATEGORY_MODIFICATION_ACK = "Modification acknowledgement"
CATEGORY_CANCELLATION_ACK = "Cancellation acknowledgement"
CATEGORY_MISSING_INFO = "Missing order information"
CATEGORY_PRODUCT_INQUIRY = "Product inquiry"
CATEGORY_SAME_DAY_REJECTION = "Same-day rejection"
CATEGORY_PAYMENT_ACK = "Payment acknowledgement"
CATEGORY_CAPACITY_CONFLICT = "Capacity conflict"
CATEGORY_OUTSTANDING_REMINDER = "Outstanding payment reminder"


@dataclass
class CustomerReply:
    reply_id: str
    reply_key: str
    customer: str
    order_id: Optional[str]
    category: str
    draft_text: str
    requires_meera_action: bool
    priority: str = "Normal"  # "High", "Medium", "Normal"
    status: str = "Pending"  # "Pending" or "Handled"
    version_signature: str = ""
    is_draft: bool = True
    disclaimer: str = REPLY_DISCLAIMER

    def to_dict(self) -> dict[str, Any]:
        return {
            "reply_id": self.reply_id,
            "reply_key": self.reply_key,
            "customer": self.customer,
            "order_id": self.order_id,
            "category": self.category,
            "draft_text": self.draft_text,
            "requires_meera_action": self.requires_meera_action,
            "priority": self.priority,
            "status": self.status,
            "version_signature": self.version_signature,
            "is_draft": self.is_draft,
            "disclaimer": self.disclaimer,
        }


def _format_items_summary(order: Order) -> str:
    parts = []
    for item in order.items:
        eggless = " (eggless)" if item.eggless else ""
        qty = item.quantity.normalize()
        unit = f" {item.unit}" if item.unit == "kg" else ""
        parts.append(f"{qty}{unit} {item.product}{eggless}")
    return ", ".join(parts)


def _compute_signature(*parts: Any) -> str:
    raw = "|".join(str(p) for p in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _resolve_reply_status(
    reply_key: str,
    version_signature: str,
    default_draft: str,
    existing_reply_states: Optional[dict[str, dict[str, Any]]],
) -> tuple[str, str]:
    """Preserve Handled status & text if no new relevant event changed version_signature."""
    if not existing_reply_states:
        return "Pending", default_draft
    prev = existing_reply_states.get(reply_key)
    if (
        prev
        and prev.get("status") == "Handled"
        and prev.get("version_signature") == version_signature
    ):
        return "Handled", str(prev.get("draft_text") or default_draft)
    return "Pending", default_draft


def generate_replies(
    orders: list[Order],
    events: list[EventRecord],
    existing_reply_states: Optional[dict[str, dict[str, Any]]] = None,
) -> list[CustomerReply]:
    """Generate consolidated, rule-compliant WhatsApp draft replies.

    Consolidates related events per order (e.g. Rohit order + modification -> one updated reply;
    Kavya order + Rs 1,000 GPay advance -> one consolidated payment + order reply).
    Never regenerates already-Handled drafts unless a new relevant event updates the order/event signature.
    """
    replies: list[CustomerReply] = []
    counter = 0

    def next_id() -> str:
        nonlocal counter
        counter += 1
        return f"RPL-{counter:03d}"

    events_by_order: dict[str, list[EventRecord]] = {}
    for ev in events:
        if ev.order_id:
            events_by_order.setdefault(ev.order_id, []).append(ev)

    for order in orders:
        bill = calculate_order_bill(order)
        items_str = _format_items_summary(order)
        order_events = events_by_order.get(order.order_id, [])
        order_event_types = {e.event_type for e in order_events}
        reply_key = f"order:{order.order_id}"
        version_sig = _compute_signature(
            order.order_id,
            order.status,
            tuple(order.source_message_ids),
            bill.final_bill,
            bill.total_paid,
            order.notice_verified,
        )

        if order.status == OrderStatus.ACCEPTED.value:
            fulfilment = (
                f"delivery to {order.delivery_address}"
                if order.fulfilment_type == "delivery"
                else "pickup"
            )
            discount_note = (
                f" (10% discount -Rs {bill.discount_amount})"
                if bill.discount_amount > 0
                else ""
            )
            delivery_note = (
                "free delivery"
                if order.fulfilment_type == "delivery" and bill.delivery_fee == 0
                else f"delivery Rs {bill.delivery_fee}"
                if order.fulfilment_type == "delivery"
                else "pickup (no delivery fee)"
            )
            notice_prompt = (
                " Please confirm your preferred time slot so we can verify 24h notice."
                if not order.notice_verified
                else ""
            )

            if EventType.PAYMENT.value in order_event_types and bill.total_paid > Decimal("0.00"):
                category = CATEGORY_PAYMENT_ACK
                balance_part = (
                    f"Remaining balance: Rs {bill.outstanding}."
                    if bill.outstanding > 0
                    else "Fully paid — thank you!"
                )
                draft = (
                    f"Hi {order.customer}! Noted your reported advance of Rs {bill.total_paid} for {order.order_id} "
                    f"({items_str}, {order.requested_date}, {fulfilment}; pending bank/UPI check). "
                    f"Subtotal Rs {bill.item_subtotal}{discount_note}, {delivery_note}. "
                    f"Final bill: Rs {bill.final_bill}. {balance_part}{notice_prompt}"
                )
            elif EventType.MODIFY_ORDER.value in order_event_types:
                category = CATEGORY_MODIFICATION_ACK
                draft = (
                    f"Hi {order.customer}! Updated {order.order_id} as requested: {items_str} on "
                    f"{order.requested_date} ({fulfilment}). "
                    f"Subtotal Rs {bill.item_subtotal}{discount_note}, {delivery_note}. "
                    f"Updated total: Rs {bill.final_bill}.{notice_prompt}"
                )
            else:
                category = CATEGORY_ORDER_CONFIRMATION
                dup_note = (
                    " (Note: duplicate message received and ignored; only one order logged.)"
                    if order.duplicate_message_ids
                    else ""
                )
                draft = (
                    f"Hi {order.customer}! Your order {order.order_id} for {items_str} on "
                    f"{order.requested_date} ({fulfilment}) is noted. "
                    f"Subtotal Rs {bill.item_subtotal}{discount_note}, {delivery_note}. "
                    f"Final bill: Rs {bill.final_bill}.{notice_prompt}{dup_note}"
                )

            status, final_draft = _resolve_reply_status(
                reply_key, version_sig, draft, existing_reply_states
            )
            replies.append(
                CustomerReply(
                    reply_id=next_id(),
                    reply_key=reply_key,
                    customer=order.customer,
                    order_id=order.order_id,
                    category=category,
                    draft_text=final_draft,
                    requires_meera_action=not order.notice_verified,
                    priority="High"
                    if not order.notice_verified
                    else ("Medium" if category in {CATEGORY_PAYMENT_ACK, CATEGORY_MODIFICATION_ACK} else "Normal"),
                    status=status,
                    version_signature=version_sig,
                )
            )

            # Generate a separate Outstanding payment reminder only once the initial confirmation
            # has already been marked Handled and balance remains unpaid.
            if status == "Handled" and bill.outstanding > Decimal("0.00"):
                rem_key = f"reminder:{order.order_id}"
                rem_sig = _compute_signature(rem_key, bill.outstanding, tuple(order.source_message_ids))
                rem_draft = (
                    f"Hi {order.customer}, quick reminder for {order.order_id} ({order.requested_date}): "
                    f"balance due is Rs {bill.outstanding}. Please share payment confirmation once sent."
                )
                rem_status, rem_text = _resolve_reply_status(
                    rem_key, rem_sig, rem_draft, existing_reply_states
                )
                replies.append(
                    CustomerReply(
                        reply_id=next_id(),
                        reply_key=rem_key,
                        customer=order.customer,
                        order_id=order.order_id,
                        category=CATEGORY_OUTSTANDING_REMINDER,
                        draft_text=rem_text,
                        requires_meera_action=False,
                        status=rem_status,
                        version_signature=rem_sig,
                    )
                )

        elif order.status == OrderStatus.REJECTED.value:
            draft = (
                f"Hi {order.customer}, thanks for messaging! Because we require at least 24 hours' notice, "
                f"we cannot take a same-day order for {order.requested_date}. "
                f"Would you like to schedule this for a later date, subject to availability?"
            )
            status, final_draft = _resolve_reply_status(
                reply_key, version_sig, draft, existing_reply_states
            )
            replies.append(
                CustomerReply(
                    reply_id=next_id(),
                    reply_key=reply_key,
                    customer=order.customer,
                    order_id=order.order_id,
                    category=CATEGORY_SAME_DAY_REJECTION,
                    draft_text=final_draft,
                    requires_meera_action=False,
                    priority="High",
                    status=status,
                    version_signature=version_sig,
                )
            )

        elif order.status == OrderStatus.CANCELLED.value:
            refund_text = (
                f" Your advance of Rs {bill.refund_due} is recorded and will be refunded shortly."
                if bill.refund_due > Decimal("0.00")
                else ""
            )
            draft = (
                f"Hi {order.customer}, your order {order.order_id} has been cancelled as requested."
                f"{refund_text}"
            )
            status, final_draft = _resolve_reply_status(
                reply_key, version_sig, draft, existing_reply_states
            )
            replies.append(
                CustomerReply(
                    reply_id=next_id(),
                    reply_key=reply_key,
                    customer=order.customer,
                    order_id=order.order_id,
                    category=CATEGORY_CANCELLATION_ACK,
                    draft_text=final_draft,
                    requires_meera_action=bill.refund_due > Decimal("0.00"),
                    status=status,
                    version_signature=version_sig,
                )
            )

        elif order.status == OrderStatus.NEEDS_CAPACITY_REVIEW.value:
            draft = (
                f"Hi {order.customer}, we received your request for {items_str} on {order.requested_date}. "
                f"We are checking our 4 kg daily cake capacity for that date and will confirm shortly."
            )
            status, final_draft = _resolve_reply_status(
                reply_key, version_sig, draft, existing_reply_states
            )
            replies.append(
                CustomerReply(
                    reply_id=next_id(),
                    reply_key=reply_key,
                    customer=order.customer,
                    order_id=order.order_id,
                    category=CATEGORY_CAPACITY_CONFLICT,
                    draft_text=final_draft,
                    requires_meera_action=True,
                    priority="High",
                    status=status,
                    version_signature=version_sig,
                )
            )

        elif order.status == OrderStatus.NEEDS_CLARIFICATION.value:
            if any("Same as last time" in n for n in order.clarification_notes):
                draft = (
                    f"Hi {order.customer}! Happy to help — we don't have your previous order details saved here. "
                    f"Could you share your previous items, quantities, required date/time, and pickup or delivery details?"
                )
            else:
                details = "; ".join(order.clarification_notes)
                draft = (
                    f"Hi {order.customer}, thanks for your message! Please clarify these details so we can "
                    f"confirm your order: {details}"
                )
            status, final_draft = _resolve_reply_status(
                reply_key, version_sig, draft, existing_reply_states
            )
            replies.append(
                CustomerReply(
                    reply_id=next_id(),
                    reply_key=reply_key,
                    customer=order.customer,
                    order_id=order.order_id,
                    category=CATEGORY_MISSING_INFO,
                    draft_text=final_draft,
                    requires_meera_action=True,
                    priority="High",
                    status=status,
                    version_signature=version_sig,
                )
            )

    # Non-order event drafts (Product inquiries, duplicates for review, unmatched manual reviews)
    for event in events:
        if event.event_type == EventType.INQUIRY.value:
            topic = str(event.details.get("topic", ""))
            ev_key = f"event:{event.message_id}"
            ev_sig = _compute_signature(ev_key, event.event_type, topic)
            if "gluten" in topic.lower():
                draft = (
                    f"Hi {event.customer}, thanks for checking! Let Meera verify kitchen feasibility and "
                    f"cross-contamination precautions for gluten-free requests and get back to you before confirming."
                )
            else:
                draft = (
                    f"Hi {event.customer}, thanks for reaching out! Meera is checking your question "
                    f"(\"{topic}\") and will confirm shortly."
                )
            status, final_draft = _resolve_reply_status(
                ev_key, ev_sig, draft, existing_reply_states
            )
            replies.append(
                CustomerReply(
                    reply_id=next_id(),
                    reply_key=ev_key,
                    customer=event.customer,
                    order_id=None,
                    category=CATEGORY_PRODUCT_INQUIRY,
                    draft_text=final_draft,
                    requires_meera_action=True,
                    priority="High",
                    status=status,
                    version_signature=ev_sig,
                )
            )
        elif event.order_id is None and event.event_type in {
            EventType.PAYMENT.value,
            EventType.CANCEL_ORDER.value,
            EventType.UNKNOWN.value,
        }:
            ev_key = f"event:{event.message_id}"
            ev_sig = _compute_signature(ev_key, event.event_type, event.summary)
            draft = (
                f"Hi {event.customer}, thanks for your message! Could you share a bit more detail "
                f"so we can match it to your order?"
            )
            status, final_draft = _resolve_reply_status(
                ev_key, ev_sig, draft, existing_reply_states
            )
            replies.append(
                CustomerReply(
                    reply_id=next_id(),
                    reply_key=ev_key,
                    customer=event.customer,
                    order_id=None,
                    category=CATEGORY_MISSING_INFO,
                    draft_text=final_draft,
                    requires_meera_action=True,
                    status=status,
                    version_signature=ev_sig,
                )
            )

    return replies
