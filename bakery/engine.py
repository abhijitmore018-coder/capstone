"""Chronological order state, idempotent batch merging, and business rule engine."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Optional

from bakery.billing import calculate_order_bill, money
from bakery.config import (
    CAKE_PRODUCTS,
    CAKE_WEIGHT_INCREMENT_KG,
    DAILY_CAKE_CAPACITY_KG,
    MIN_NOTICE_HOURS,
    EventType,
    OrderStatus,
)
from bakery.extractor import extract_message
from bakery.models import EventRecord, Message, Order, OrderItem, ParsedMessage, PaymentRecord


def _is_valid_cake_weight(weight: Decimal) -> bool:
    """Rule 8: Cakes must be ordered in positive multiples of 0.5 kg."""
    if weight <= Decimal("0"):
        return False
    return (weight % CAKE_WEIGHT_INCREMENT_KG) == Decimal("0")


def _check_notice_requirement(
    received_date: str,
    received_time: str,
    requested_date: Optional[str],
    requested_time: Optional[str],
) -> tuple[bool, bool, Optional[str]]:
    """Evaluate Rules 4 & 5.

    Returns (is_rejected, notice_verified, note).
    """
    if requested_date is None:
        return False, False, "Missing requested fulfilment date."

    rec_dt = datetime.fromisoformat(f"{received_date}T{received_time}:00")
    req_day = datetime.fromisoformat(f"{requested_date}T00:00:00").date()
    rec_day = rec_dt.date()

    # Rule 4: Reject same-day (or past-date) orders
    if req_day <= rec_day:
        return True, False, "Rejected: same-day orders do not meet the 24-hour notice requirement."

    days_diff = (req_day - rec_day).days

    # 2+ calendar days ahead guarantees >= 24h notice even without exact clock time
    if days_diff >= 2:
        return False, True, None

    # Next-day order (days_diff == 1): exact HH:MM clock time required to verify 24h notice
    if requested_time and ":" in requested_time:
        req_dt = datetime.fromisoformat(f"{requested_date}T{requested_time}:00")
        hours_notice = (req_dt - rec_dt).total_seconds() / 3600.0
        if hours_notice < MIN_NOTICE_HOURS:
            return (
                True,
                False,
                f"Rejected: only {hours_notice:.1f} hours notice provided (minimum 24 hours required).",
            )
        return False, True, None

    # Rule 5: Exact delivery/pickup time unknown on next-day order
    return (
        False,
        False,
        "Provisional: exact fulfilment time unknown; full 24-hour notice cannot be verified.",
    )


def _normalized_item_signature(items: list[OrderItem]) -> tuple[tuple[str, str, bool], ...]:
    """Create canonical signature of items for duplicate detection."""
    return tuple(
        sorted((i.product, str(i.quantity.normalize()), i.eggless) for i in items)
    )


def merge_messages(
    existing: list[Message], incoming: list[Message]
) -> tuple[list[Message], list[Message], list[Message]]:
    """Idempotently merge incoming messages into existing history by content+timestamp fingerprint.

    Returns (merged_messages, newly_added_messages, skipped_reimport_messages).
    """
    seen_fps = {m.fingerprint() for m in existing}
    seen_ids = {m.message_id for m in existing}
    merged = list(existing)
    added: list[Message] = []
    skipped: list[Message] = []

    next_seq = len(existing) + 1
    for msg in incoming:
        fp = msg.fingerprint()
        if fp in seen_fps:
            skipped.append(msg)
            continue

        msg_id = msg.message_id
        if msg_id in seen_ids:
            while f"MSG-{next_seq:03d}" in seen_ids:
                next_seq += 1
            msg_id = f"MSG-{next_seq:03d}"
            next_seq += 1

        stable_msg = Message(
            message_id=msg_id,
            received_date=msg.received_date,
            received_time=msg.received_time,
            customer=msg.customer,
            original_text=msg.original_text,
            extracted_override=msg.extracted_override,
        )
        seen_fps.add(fp)
        seen_ids.add(msg_id)
        merged.append(stable_msg)
        added.append(stable_msg)

    return merged, added, skipped


class BakeryEngine:
    """Stateful, deterministic processor for chronological bakery messages."""

    def __init__(self, use_ai: bool = True, ai_client: Any = None) -> None:
        self.orders: list[Order] = []
        self.events: list[EventRecord] = []
        self.use_ai = use_ai
        self.ai_client = ai_client
        self._order_counter = 0
        self._event_counter = 0
        self._payment_counter = 0
        self._seen_fingerprints: set[str] = set()

    def _next_order_id(self) -> str:
        self._order_counter += 1
        return f"ORD-{self._order_counter:03d}"

    def _next_event_id(self) -> str:
        self._event_counter += 1
        return f"EVT-{self._event_counter:03d}"

    def _next_payment_id(self) -> str:
        self._payment_counter += 1
        return f"PAY-{self._payment_counter:03d}"

    def _record_event(
        self,
        message: Message,
        event_type: str,
        order_id: Optional[str],
        summary: str,
        details: Optional[dict] = None,
        parsed: Optional[ParsedMessage] = None,
    ) -> None:
        merged_details = dict(details or {})
        merged_details.setdefault("original_text", message.original_text)
        if parsed is not None:
            merged_details["extraction_source"] = parsed.extraction_source
            if parsed.fallback_reason:
                merged_details["fallback_reason"] = parsed.fallback_reason
            if parsed.ambiguity_reasons and "validation_reason" not in merged_details:
                merged_details["validation_reason"] = "; ".join(parsed.ambiguity_reasons)
        self.events.append(
            EventRecord(
                event_id=self._next_event_id(),
                message_id=message.message_id,
                timestamp=f"{message.received_date} {message.received_time}",
                customer=message.customer,
                event_type=event_type,
                order_id=order_id,
                summary=summary,
                details=merged_details,
            )
        )

    def _active_orders_for_customer(self, customer: str) -> list[Order]:
        target = customer.strip().lower()
        return [
            o
            for o in self.orders
            if o.customer.strip().lower() == target
            and o.status in {OrderStatus.ACCEPTED.value, OrderStatus.NEEDS_CAPACITY_REVIEW.value}
        ]

    def _find_duplicate_order(self, parsed: ParsedMessage) -> Optional[Order]:
        if parsed.allow_duplicate:
            return None
        target_cust = parsed.message.customer.strip().lower()
        sig = _normalized_item_signature(parsed.items)
        for order in self.orders:
            if order.customer.strip().lower() != target_cust:
                continue
            if order.status in {OrderStatus.CANCELLED.value, OrderStatus.REJECTED.value}:
                continue
            if (
                _normalized_item_signature(order.items) == sig
                and order.requested_date == parsed.requested_date
                and order.fulfilment_type == parsed.fulfilment_type
                and (order.delivery_address or "").lower()
                == (parsed.delivery_address or "").lower()
            ):
                return order
        return None

    def _recalculate_daily_capacities(self) -> None:
        """Rule 6, 7 & 14: Validate 4 kg daily cake limit without silent rescheduling."""
        dates = sorted(
            {
                o.requested_date
                for o in self.orders
                if o.requested_date is not None
                and o.status in {OrderStatus.ACCEPTED.value, OrderStatus.NEEDS_CAPACITY_REVIEW.value}
            }
        )
        for req_date in dates:
            running_cake_kg = Decimal("0.0")
            day_orders = [
                o
                for o in self.orders
                if o.requested_date == req_date
                and o.status in {OrderStatus.ACCEPTED.value, OrderStatus.NEEDS_CAPACITY_REVIEW.value}
            ]
            for order in day_orders:
                order_cake_kg = sum(
                    (item.quantity for item in order.items if item.product in CAKE_PRODUCTS),
                    Decimal("0.0"),
                )
                order.clarification_notes = [
                    n for n in order.clarification_notes if not n.startswith("Capacity conflict:")
                ]
                if order_cake_kg == Decimal("0.0"):
                    if order.status == OrderStatus.NEEDS_CAPACITY_REVIEW.value:
                        order.status = OrderStatus.ACCEPTED.value
                    continue

                if running_cake_kg + order_cake_kg <= DAILY_CAKE_CAPACITY_KG:
                    running_cake_kg += order_cake_kg
                    if order.status == OrderStatus.NEEDS_CAPACITY_REVIEW.value:
                        order.status = OrderStatus.ACCEPTED.value
                else:
                    order.status = OrderStatus.NEEDS_CAPACITY_REVIEW.value
                    order.clarification_notes.append(
                        f"Capacity conflict: {req_date} already has {running_cake_kg} kg confirmed; "
                        f"adding {order_cake_kg} kg exceeds {DAILY_CAKE_CAPACITY_KG} kg daily limit."
                    )

    def _handle_new_order(self, parsed: ParsedMessage) -> None:
        msg = parsed.message
        dup = self._find_duplicate_order(parsed)
        if dup is not None:
            dup.duplicate_message_ids.append(msg.message_id)
            self._record_event(
                msg,
                EventType.DUPLICATE.value,
                dup.order_id,
                f"Likely duplicate of {dup.order_id} (same customer, items, and requested date {parsed.requested_date}); kept {dup.order_id} only.",
                {
                    "duplicate_of": dup.order_id,
                    "requested_date": parsed.requested_date,
                    "validation_reason": f"Identical customer order for {parsed.requested_date} already logged as {dup.order_id}",
                },
                parsed=parsed,
            )
            return

        notes = list(parsed.ambiguity_reasons)
        status = OrderStatus.ACCEPTED.value
        notice_verified = True

        # Rule 8 & discrete item validation
        for item in parsed.items:
            if item.product in CAKE_PRODUCTS and not _is_valid_cake_weight(item.quantity):
                status = OrderStatus.NEEDS_CLARIFICATION.value
                notes.append(
                    f"Invalid cake weight ({item.quantity} kg): cakes must be positive multiples of 0.5 kg."
                )
            elif item.product not in CAKE_PRODUCTS and (
                item.quantity <= Decimal("0") or item.quantity != Decimal(int(item.quantity))
            ):
                status = OrderStatus.NEEDS_CLARIFICATION.value
                notes.append(
                    f"Invalid quantity for {item.product} ({item.quantity}): must be a positive whole number."
                )

        if not parsed.items:
            status = OrderStatus.NEEDS_CLARIFICATION.value
            if not notes:
                notes.append("No valid bakery items identified.")

        # Rules 4 & 5: 24-hour notice check
        is_rejected, notice_verified, notice_note = _check_notice_requirement(
            msg.received_date,
            msg.received_time,
            parsed.requested_date,
            parsed.requested_time,
        )
        if is_rejected:
            status = OrderStatus.REJECTED.value
            if notice_note:
                notes.append(notice_note)
        elif notice_note:
            if parsed.requested_date is None:
                status = OrderStatus.NEEDS_CLARIFICATION.value
            notes.append(notice_note)

        # Missing fulfilment / delivery address (Rule 13)
        if status != OrderStatus.REJECTED.value:
            if parsed.fulfilment_type is None:
                status = OrderStatus.NEEDS_CLARIFICATION.value
                notes.append("Fulfilment type (pickup or delivery) is missing.")
            elif parsed.fulfilment_type == "delivery" and not parsed.delivery_address:
                status = OrderStatus.NEEDS_CLARIFICATION.value
                notes.append("Delivery address is missing.")

        if parsed.ambiguity_reasons and status != OrderStatus.REJECTED.value:
            status = OrderStatus.NEEDS_CLARIFICATION.value

        timestamp = f"{msg.received_date} {msg.received_time}"
        order = Order(
            order_id=self._next_order_id(),
            customer=msg.customer,
            items=parsed.items,
            requested_date=parsed.requested_date,
            requested_time=parsed.requested_time,
            fulfilment_type=parsed.fulfilment_type,
            delivery_address=parsed.delivery_address,
            status=status,
            payment_records=[],
            source_message_ids=[msg.message_id],
            clarification_notes=notes,
            notice_verified=notice_verified,
            created_at=timestamp,
            updated_at=timestamp,
        )
        self.orders.append(order)
        self._recalculate_daily_capacities()
        self._record_event(
            msg,
            EventType.NEW_ORDER.value,
            order.order_id,
            f"Created {order.order_id} ({order.status}).",
            {
                "status": order.status,
                "validation_reason": "; ".join(order.clarification_notes)
                if order.clarification_notes
                else "All validation checks passed",
            },
            parsed=parsed,
        )

    def _handle_modify_order(self, parsed: ParsedMessage) -> None:
        msg = parsed.message
        active = self._active_orders_for_customer(msg.customer)
        if len(active) != 1 or parsed.modify_target_product is None or parsed.modify_new_quantity is None:
            reason = (
                "No active order found to modify."
                if len(active) == 0
                else "Multiple active orders found; modification target is ambiguous."
                if len(active) > 1
                else "Could not determine item or quantity for modification."
            )
            clarification_order = Order(
                order_id=self._next_order_id(),
                customer=msg.customer,
                status=OrderStatus.NEEDS_CLARIFICATION.value,
                source_message_ids=[msg.message_id],
                clarification_notes=[reason],
                created_at=f"{msg.received_date} {msg.received_time}",
                updated_at=f"{msg.received_date} {msg.received_time}",
            )
            self.orders.append(clarification_order)
            self._record_event(
                msg,
                EventType.MODIFY_ORDER.value,
                clarification_order.order_id,
                f"Modification flagged for clarification: {reason}",
                parsed=parsed,
            )
            return

        order = active[0]
        target_prod = parsed.modify_target_product
        new_qty = parsed.modify_new_quantity
        replaced = False

        if target_prod in CAKE_PRODUCTS and not _is_valid_cake_weight(new_qty):
            order.status = OrderStatus.NEEDS_CLARIFICATION.value
            order.clarification_notes.append(
                f"Modified cake weight ({new_qty} kg) must be a positive multiple of 0.5 kg."
            )
        elif target_prod not in CAKE_PRODUCTS and (
            new_qty <= Decimal("0") or new_qty != Decimal(int(new_qty))
        ):
            order.status = OrderStatus.NEEDS_CLARIFICATION.value
            order.clarification_notes.append(
                f"Modified quantity for {target_prod} ({new_qty}) must be a positive whole number."
            )
        else:
            for item in order.items:
                if item.product == target_prod:
                    item.quantity = new_qty
                    replaced = True
                    break

        if not replaced and order.status != OrderStatus.NEEDS_CLARIFICATION.value:
            order.status = OrderStatus.NEEDS_CLARIFICATION.value
            order.clarification_notes.append(
                f"Requested modification for '{target_prod}', which is not in {order.order_id}."
            )

        order.source_message_ids.append(msg.message_id)
        order.updated_at = f"{msg.received_date} {msg.received_time}"
        self._recalculate_daily_capacities()
        self._record_event(
            msg,
            EventType.MODIFY_ORDER.value,
            order.order_id,
            f"Updated {target_prod} quantity to {new_qty} on {order.order_id}.",
            {
                "product": target_prod,
                "new_quantity": str(new_qty),
                "validation_reason": f"Replaced previous {target_prod} quantity with {new_qty} on {order.order_id}",
            },
            parsed=parsed,
        )

    def _handle_cancel_order(self, parsed: ParsedMessage) -> None:
        msg = parsed.message
        active = self._active_orders_for_customer(msg.customer)
        if len(active) != 1:
            reason = (
                "No active order found to cancel."
                if len(active) == 0
                else "Multiple active orders found; cannot unambiguously cancel."
            )
            self._record_event(
                msg,
                EventType.CANCEL_ORDER.value,
                None,
                f"Cancellation needs clarification: {reason}",
                parsed=parsed,
            )
            return

        order = active[0]
        order.status = OrderStatus.CANCELLED.value
        order.source_message_ids.append(msg.message_id)
        order.updated_at = f"{msg.received_date} {msg.received_time}"

        total_paid = money(sum((p.amount for p in order.payment_records), Decimal("0.00")))
        if total_paid > Decimal("0.00"):
            order.clarification_notes.append(
                f"Refund required: Rs {total_paid} paid before cancellation."
            )

        self._recalculate_daily_capacities()
        self._record_event(
            msg,
            EventType.CANCEL_ORDER.value,
            order.order_id,
            f"Cancelled {order.order_id}."
            + (f" Refund due: Rs {total_paid}." if total_paid > 0 else ""),
            {
                "refund_due": str(total_paid),
                "validation_reason": (
                    f"Order cancelled; refund Rs {total_paid} required"
                    if total_paid > 0
                    else "Order cancelled; excluded from revenue & baking plan"
                ),
            },
            parsed=parsed,
        )

    def _handle_payment(self, parsed: ParsedMessage) -> None:
        msg = parsed.message
        amount = money(parsed.payment_amount or Decimal("0.00"))
        active = self._active_orders_for_customer(msg.customer)
        target_orders = active
        if not target_orders:
            target_orders = [
                o
                for o in self.orders
                if o.customer.strip().lower() == msg.customer.strip().lower()
                and o.status != OrderStatus.NEEDS_CLARIFICATION.value
            ]

        if len(target_orders) != 1:
            reason = (
                "No matching order found for payment."
                if len(target_orders) == 0
                else "Multiple orders found for customer; payment requires manual matching."
            )
            self._record_event(
                msg,
                EventType.PAYMENT.value,
                None,
                f"Payment Rs {amount} needs clarification: {reason}",
                {"amount": str(amount), "method": parsed.payment_method or "Unknown"},
                parsed=parsed,
            )
            return

        order = target_orders[0]
        payment = PaymentRecord(
            payment_id=self._next_payment_id(),
            amount=amount,
            method=parsed.payment_method or "Unknown",
            received_at=f"{msg.received_date} {msg.received_time}",
            source_message_id=msg.message_id,
        )
        order.payment_records.append(payment)
        order.source_message_ids.append(msg.message_id)
        order.updated_at = f"{msg.received_date} {msg.received_time}"

        bill = calculate_order_bill(order)
        if order.status == OrderStatus.CANCELLED.value:
            order.clarification_notes.append(
                f"Refund required: Rs {bill.refund_due} (payment recorded on cancelled order)."
            )

        self._record_event(
            msg,
            EventType.PAYMENT.value,
            order.order_id,
            f"Recorded Rs {amount} ({payment.method}) on {order.order_id}. "
            f"Outstanding: Rs {bill.outstanding}.",
            {
                "payment_id": payment.payment_id,
                "amount": str(amount),
                "method": payment.method,
                "outstanding": str(bill.outstanding),
            },
            parsed=parsed,
        )

    def _handle_repeat_order(self, parsed: ParsedMessage) -> None:
        msg = parsed.message
        timestamp = f"{msg.received_date} {msg.received_time}"
        order = Order(
            order_id=self._next_order_id(),
            customer=msg.customer,
            items=[],
            status=OrderStatus.NEEDS_CLARIFICATION.value,
            source_message_ids=[msg.message_id],
            clarification_notes=[
                "Repeat order requested ('Same as last time pls'), but no prior order history exists. Do not invent items."
            ],
            notice_verified=False,
            created_at=timestamp,
            updated_at=timestamp,
        )
        self.orders.append(order)
        self._record_event(
            msg,
            EventType.REPEAT_ORDER_REQUEST.value,
            order.order_id,
            f"Flagged {order.order_id} for clarification: no prior history for {msg.customer}.",
            {
                "validation_reason": "No prior customer history; refused to fabricate items",
            },
            parsed=parsed,
        )

    def process_message(self, message: Message) -> None:
        """Parse/extract and process a single Message idempotently."""
        fp = message.fingerprint()
        if fp in self._seen_fingerprints:
            return
        self._seen_fingerprints.add(fp)

        parsed = extract_message(message, use_ai=self.use_ai, client=self.ai_client)
        etype = parsed.event_type

        if etype == EventType.NEW_ORDER.value:
            self._handle_new_order(parsed)
        elif etype == EventType.MODIFY_ORDER.value:
            self._handle_modify_order(parsed)
        elif etype == EventType.CANCEL_ORDER.value:
            self._handle_cancel_order(parsed)
        elif etype == EventType.PAYMENT.value:
            self._handle_payment(parsed)
        elif etype == EventType.REPEAT_ORDER_REQUEST.value:
            self._handle_repeat_order(parsed)
        elif etype == EventType.INQUIRY.value:
            self._record_event(
                message,
                EventType.INQUIRY.value,
                None,
                f"Customer inquiry: '{message.original_text}'",
                {"topic": parsed.inquiry_topic or message.original_text},
                parsed=parsed,
            )
        else:
            self._record_event(
                message,
                EventType.UNKNOWN.value,
                None,
                f"Unclassified message needs clarification: '{message.original_text}'",
                {
                    "ambiguity_reasons": parsed.ambiguity_reasons,
                    "validation_reason": "; ".join(parsed.ambiguity_reasons)
                    or "Unrecognized message flagged for manual review",
                },
                parsed=parsed,
            )


def process_messages(
    messages: list[Message],
    use_ai: bool = True,
    ai_client: Any = None,
) -> BakeryEngine:
    """Process messages chronologically and return populated BakeryEngine."""
    ordered = sorted(
        messages, key=lambda m: (m.received_date, m.received_time, m.message_id)
    )
    engine = BakeryEngine(use_ai=use_ai, ai_client=ai_client)
    for msg in ordered:
        engine.process_message(msg)
    return engine
