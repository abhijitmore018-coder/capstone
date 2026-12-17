"""Automated business rule and end-to-end tests for Meera's Bakery OS."""

from decimal import Decimal

import pytest

from bakery.billing import (
    calculate_cupcake_price,
    calculate_order_bill,
    calculate_quote_bill,
    summarize_revenue,
)
from bakery.config import (
    PRODUCT_BROWNIE,
    PRODUCT_CHOCOLATE_TRUFFLE,
    PRODUCT_CUPCAKE,
    PRODUCT_RED_VELVET,
    EventType,
    OrderStatus,
)
from bakery.engine import process_messages
from bakery.models import Message, OrderItem
from bakery.planner import build_baking_plan
from bakery.replies import generate_replies
from bakery.storage import DEFAULT_MESSAGES_PATH, load_messages


def _msg(msg_id: str, time_str: str, customer: str, text: str, date_str: str = "2026-12-16") -> Message:
    return Message(
        message_id=msg_id,
        received_date=date_str,
        received_time=time_str,
        customer=customer,
        original_text=text,
    )


def test_rule_1_case_insensitive_discount_on_items_only():
    items = [OrderItem(PRODUCT_CHOCOLATE_TRUFFLE, Decimal("1"), "kg", False, Decimal("800.00"))]
    for name in ("Anjali", "ANJALI", "farhan", "kAvYa"):
        bill = calculate_quote_bill(name, items, "delivery")
        assert bill.item_subtotal == Decimal("800.00")
        assert bill.discount_amount == Decimal("80.00")
        assert bill.discounted_subtotal == Decimal("720.00")
        # Discount applies to items only, delivery Rs 80 still added
        assert bill.delivery_fee == Decimal("80.00")
        assert bill.final_bill == Decimal("800.00")

    non_vip = calculate_quote_bill("Rohit", items, "delivery")
    assert non_vip.discount_amount == Decimal("0.00")
    assert non_vip.final_bill == Decimal("880.00")


def test_rule_2_and_3_delivery_threshold_after_discount_and_free_pickup():
    # 2 kg red velvet = 1900; 10% Kavya discount -> 1710 (>= 1500 -> free delivery)
    items_high = [OrderItem(PRODUCT_RED_VELVET, Decimal("2"), "kg", False, Decimal("950.00"))]
    bill_high = calculate_quote_bill("Kavya", items_high, "delivery")
    assert bill_high.discounted_subtotal == Decimal("1710.00")
    assert bill_high.delivery_fee == Decimal("0.00")

    # 2 kg chocolate truffle = 1600; 10% Anjali discount -> 1440 (< 1500 -> Rs 80 delivery!)
    items_edge = [OrderItem(PRODUCT_CHOCOLATE_TRUFFLE, Decimal("2"), "kg", False, Decimal("800.00"))]
    bill_edge = calculate_quote_bill("Anjali", items_edge, "delivery")
    assert bill_edge.item_subtotal == Decimal("1600.00")
    assert bill_edge.discounted_subtotal == Decimal("1440.00")
    assert bill_edge.delivery_fee == Decimal("80.00")
    assert bill_edge.final_bill == Decimal("1520.00")

    # Pickup is always free
    bill_pickup = calculate_quote_bill("Rohit", items_edge, "pickup")
    assert bill_pickup.delivery_fee == Decimal("0.00")


def test_rule_4_and_5_24_hour_notice_and_provisional_unknown_time():
    msgs = [
        _msg("M1", "14:30", "Kiran", "1 kg chocolate cake today 7pm deliver possible?"),
        _msg("M2", "10:00", "Priya", "1 kg chocolate truffle tomorrow 8am pickup"),
        _msg("M3", "10:05", "Kavya", "2 kg choco truffle tmrw, delivery to Jayanagar"),
        _msg("M4", "10:00", "Arjun", "1 kg chocolate truffle tomorrow 2pm pickup"),
    ]
    engine = process_messages(msgs)
    by_cust = {o.customer: o for o in engine.orders}

    # Same-day rejected
    assert by_cust["Kiran"].status == OrderStatus.REJECTED.value
    # Tomorrow 8am from 10am today is 22h -> rejected
    assert by_cust["Priya"].status == OrderStatus.REJECTED.value
    # Tomorrow unknown time -> provisional Accepted + notice_verified=False
    assert by_cust["Kavya"].status == OrderStatus.ACCEPTED.value
    assert by_cust["Kavya"].notice_verified is False
    # Tomorrow 2pm from 10am today is 28h -> Accepted + notice_verified=True
    assert by_cust["Arjun"].status == OrderStatus.ACCEPTED.value
    assert by_cust["Arjun"].notice_verified is True


def test_rule_6_7_and_14_capacity_4kg_limit_and_no_silent_reschedule():
    msgs = [
        _msg("M1", "09:00", "Asha", "2 kg chocolate truffle on fri pickup"),
        _msg("M2", "09:30", "Bala", "2 kg red velvet on fri pickup"),
        _msg("M3", "10:00", "Chetan", "1 kg chocolate truffle on fri pickup"),
        # Brownies/cupcakes do not consume the 4 kg cake capacity
        _msg("M4", "10:30", "Deepa", "24 brownies and 12 cupcakes on fri pickup"),
    ]
    engine = process_messages(msgs)
    by_cust = {o.customer: o for o in engine.orders}

    # Exactly 4 kg is allowed
    assert by_cust["Asha"].status == OrderStatus.ACCEPTED.value
    assert by_cust["Bala"].status == OrderStatus.ACCEPTED.value
    # 5th kg exceeds capacity -> flagged, never silently rescheduled
    assert by_cust["Chetan"].status == OrderStatus.NEEDS_CAPACITY_REVIEW.value
    assert by_cust["Chetan"].requested_date == "2026-12-18"
    # Non-cake order on same day still Accepted
    assert by_cust["Deepa"].status == OrderStatus.ACCEPTED.value

    plans = build_baking_plan(engine.orders)
    assert len(plans) == 1
    assert plans[0].total_cake_kg == Decimal("4.0")
    assert plans[0].remaining_cake_capacity_kg == Decimal("0.0")
    assert len(plans[0].conflict_orders) == 1
    assert "Exceeds capacity" in plans[0].capacity_status
    assert plans[0].capacity_level == "red"


def test_rule_8_cake_weights_must_be_positive_half_kg_multiples():
    msgs = [
        _msg("M1", "09:00", "Tara", "0.75 kg chocolate truffle on fri pickup"),
        _msg("M2", "09:05", "Uma", "0 kg red velvet on fri pickup"),
        _msg("M3", "09:10", "Vikram", "1.5 kg red velvet eggless on fri pickup"),
    ]
    engine = process_messages(msgs)
    by_cust = {o.customer: o for o in engine.orders}

    assert by_cust["Tara"].status == OrderStatus.NEEDS_CLARIFICATION.value
    assert by_cust["Uma"].status == OrderStatus.NEEDS_CLARIFICATION.value
    assert by_cust["Vikram"].status == OrderStatus.ACCEPTED.value


def test_rule_9_cupcake_cheapest_box_combination():
    assert calculate_cupcake_price(0) == (Decimal("0.00"), 0, 0)
    assert calculate_cupcake_price(5) == (Decimal("250.00"), 0, 5)
    assert calculate_cupcake_price(6) == (Decimal("270.00"), 1, 0)
    assert calculate_cupcake_price(10) == (Decimal("470.00"), 1, 4)
    assert calculate_cupcake_price(12) == (Decimal("540.00"), 2, 0)


def test_rule_10_and_15_payment_after_bill_overpayment_and_cancelled_refund():
    msgs = [
        _msg("M1", "09:00", "Neha", "1 kg chocolate truffle on fri pickup"),
        _msg("M2", "09:30", "Neha", "Paid 1000 on GPay"),
        _msg("M3", "10:00", "Neha", "cancel my order please"),
    ]
    engine = process_messages(msgs)
    order = engine.orders[0]
    assert order.status == OrderStatus.CANCELLED.value
    assert len(order.payment_records) == 1
    assert order.payment_records[0].amount == Decimal("1000")

    bill = calculate_order_bill(order)
    assert bill.final_bill == Decimal("0.00")
    assert bill.total_paid == Decimal("1000.00")
    assert bill.refund_due == Decimal("1000.00")

    # Overpayment on active order tracked separately
    items = [OrderItem(PRODUCT_BROWNIE, Decimal("2"), "piece", False, Decimal("60.00"))]
    from bakery.models import PaymentRecord

    bill_over = calculate_quote_bill(
        "Ria",
        items,
        "pickup",
        [PaymentRecord("P1", Decimal("200"), "Cash", "2026-12-16 10:00", "M9")],
    )
    assert bill_over.final_bill == Decimal("120.00")
    assert bill_over.outstanding == Decimal("0.00")
    assert bill_over.overpayment == Decimal("80.00")
    assert bill_over.refund_due == Decimal("80.00")


def test_rule_11_12_13_end_to_end_sample_messages_and_deterministic_rebuild():
    messages = load_messages(DEFAULT_MESSAGES_PATH)
    assert len(messages) == 12

    # Shuffle order and ensure chronological rebuild produces identical result
    reversed_engine = process_messages(list(reversed(messages)))
    normal_engine = process_messages(messages)

    assert [o.to_dict() for o in reversed_engine.orders] == [
        o.to_dict() for o in normal_engine.orders
    ]
    assert [e.to_dict() for e in reversed_engine.events] == [
        e.to_dict() for e in normal_engine.events
    ]

    by_cust = {o.customer: o for o in normal_engine.orders}

    # Anjali: ordered 1 kg tmrw evening, then cancelled
    assert by_cust["Anjali"].status == OrderStatus.CANCELLED.value
    assert calculate_order_bill(by_cust["Anjali"]).final_bill == Decimal("0.00")

    # Rohit: modified cupcakes 6 -> 12 (replaced, no second order)
    rohit_orders = [o for o in normal_engine.orders if o.customer == "Rohit"]
    assert len(rohit_orders) == 1
    rohit_bill = calculate_order_bill(rohit_orders[0])
    # 0.5 kg red velvet eggless (525) + 12 cupcakes (540) = 1065 + 80 delivery = 1145
    assert rohit_bill.item_subtotal == Decimal("1065.00")
    assert rohit_bill.delivery_fee == Decimal("80.00")
    assert rohit_bill.final_bill == Decimal("1145.00")

    # Farhan: repeat order without history -> Needs clarification
    assert by_cust["Farhan"].status == OrderStatus.NEEDS_CLARIFICATION.value
    assert by_cust["Farhan"].items == []

    # Kavya: 2 kg choco truffle (1600) + 12 brownies (720) = 2320; -10% (232) = 2088; free delivery; paid 1000
    kavya_bill = calculate_order_bill(by_cust["Kavya"])
    assert kavya_bill.item_subtotal == Decimal("2320.00")
    assert kavya_bill.discount_amount == Decimal("232.00")
    assert kavya_bill.discounted_subtotal == Decimal("2088.00")
    assert kavya_bill.delivery_fee == Decimal("0.00")
    assert kavya_bill.final_bill == Decimal("2088.00")
    assert kavya_bill.total_paid == Decimal("1000.00")
    assert kavya_bill.outstanding == Decimal("1088.00")
    assert by_cust["Kavya"].status == OrderStatus.ACCEPTED.value
    assert by_cust["Kavya"].notice_verified is False

    # Imran: 1.5 kg red velvet (1425), pickup, tomorrow unknown time -> provisional Accepted
    imran_bill = calculate_order_bill(by_cust["Imran"])
    assert by_cust["Imran"].status == OrderStatus.ACCEPTED.value
    assert by_cust["Imran"].notice_verified is False
    assert imran_bill.final_bill == Decimal("1425.00")

    # Divya: duplicate ignored; single order for 3 cookie jars (1050) + 10 cupcakes (470) = 1520 >= 1500 free delivery
    divya_orders = [o for o in normal_engine.orders if o.customer == "Divya"]
    assert len(divya_orders) == 1
    divya_bill = calculate_order_bill(divya_orders[0])
    assert divya_bill.item_subtotal == Decimal("1520.00")
    assert divya_bill.delivery_fee == Decimal("0.00")
    assert divya_bill.final_bill == Decimal("1520.00")

    # Kiran: same-day rejected
    assert by_cust["Kiran"].status == OrderStatus.REJECTED.value

    # Event history checks: Sneha inquiry & Divya duplicate
    event_types = [e.event_type for e in normal_engine.events]
    assert EventType.INQUIRY.value in event_types
    assert EventType.DUPLICATE.value in event_types

    # Revenue summary: Kavya (2088) + Imran (1425) + Rohit (1145) + Divya (1520) = 6178
    rev = summarize_revenue(normal_engine.orders)
    assert rev["active_order_count"] == Decimal("4")
    assert rev["total_item_subtotal"] == Decimal("6330.00")
    assert rev["total_discounts"] == Decimal("232.00")
    assert rev["total_delivery_fees"] == Decimal("80.00")
    assert rev["active_revenue"] == Decimal("6178.00")
    assert rev["total_collected"] == Decimal("1000.00")
    assert rev["total_outstanding"] == Decimal("5178.00")
    assert rev["total_refunds_due"] == Decimal("0.00")

    # Baking plan checks after Anjali cancellation
    from bakery.planner import summarize_production

    plans_list = build_baking_plan(normal_engine.orders)
    plans = {p.date: p for p in plans_list}
    assert plans["2026-12-17"].total_cake_kg == Decimal("3.5")
    assert plans["2026-12-17"].remaining_cake_capacity_kg == Decimal("0.5")
    assert plans["2026-12-17"].utilization_pct == 87.5
    assert plans["2026-12-17"].brownie_qty == 12
    assert plans["2026-12-18"].total_cake_kg == Decimal("0.5")
    assert plans["2026-12-18"].remaining_cake_capacity_kg == Decimal("3.5")
    assert plans["2026-12-18"].utilization_pct == 12.5
    assert plans["2026-12-18"].cupcake_qty == 12
    assert plans["2026-12-19"].total_cake_kg == Decimal("0.0")
    assert plans["2026-12-19"].remaining_cake_capacity_kg == Decimal("4.0")
    assert plans["2026-12-19"].utilization_pct == 0.0
    assert plans["2026-12-19"].cupcake_qty == 10
    assert plans["2026-12-19"].cookie_jar_qty == 3

    prod = summarize_production(plans_list)
    assert prod["total_cake_kg"] == Decimal("4.0")
    assert prod["total_cupcakes"] == 22
    assert prod["total_brownies"] == 12
    assert prod["total_cookie_jars"] == 3

    # Replies generated for orders & inquiries without inventing policies
    replies = generate_replies(normal_engine.orders, normal_engine.events)
    sneha_replies = [r for r in replies if r.customer == "Sneha"]
    assert len(sneha_replies) == 1
    assert "cross-contamination" in sneha_replies[0].draft_text.lower()
    assert "feasibility" in sneha_replies[0].draft_text.lower()
    assert by_cust["Divya"].duplicate_message_ids == ["MSG-011"]


def test_ambiguous_multi_order_modification_or_payment_flagged():
    msgs = [
        _msg("M1", "09:00", "Meena", "1 kg chocolate truffle on fri pickup"),
        _msg("M2", "09:05", "Meena", "1 kg red velvet on sat pickup"),
        _msg("M3", "09:10", "Meena", "Paid 500 on GPay"),
        _msg("M4", "09:15", "Meena", "cancel my order please"),
        _msg("M5", "09:20", "Meena", "make the chocolate truffle 2 kg"),
    ]
    engine = process_messages(msgs)
    assert len([o for o in engine.orders if o.status == OrderStatus.ACCEPTED.value]) == 2
    clarification_events = [
        e for e in engine.events if "clarification" in e.summary.lower()
    ]
    assert len(clarification_events) == 3


def test_batch_reimport_idempotency_and_repeated_payment_amounts():
    from bakery.engine import merge_messages

    initial = load_messages(DEFAULT_MESSAGES_PATH)
    # Re-importing the exact same batch must skip all 12 without duplicating orders/payments
    merged, added, skipped = merge_messages(initial, initial)
    assert len(merged) == 12
    assert len(added) == 0
    assert len(skipped) == 12

    # Repeated payment amounts at different timestamps must NOT be treated as duplicates
    m1 = _msg("M101", "16:30", "Kavya", "Paid 500 on GPay")
    m2 = _msg("M102", "17:15", "Kavya", "Paid 500 on GPay")
    merged2, added2, skipped2 = merge_messages(initial, [m1, m2])
    assert len(added2) == 2
    assert len(skipped2) == 0

    engine = process_messages(merged2, use_ai=False)
    kavya = next(o for o in engine.orders if o.customer == "Kavya")
    # 1000 original + 500 + 500 = 2000 paid
    assert len(kavya.payment_records) == 3
    assert calculate_order_bill(kavya).total_paid == Decimal("2000.00")


def test_legitimate_future_order_with_same_items_not_discarded():
    msgs = [
        _msg("M1", "09:00", "Divya", "3 cookie jars and 10 cupcakes. Deliver Fri to Koramangala"),
        _msg("M2", "10:00", "Divya", "3 cookie jars and 10 cupcakes. Deliver Sat to Koramangala"),
    ]
    engine = process_messages(msgs, use_ai=False)
    divya_orders = [o for o in engine.orders if o.customer == "Divya"]
    assert len(divya_orders) == 2
    assert {o.requested_date for o in divya_orders} == {"2026-12-18", "2026-12-19"}


def test_relative_date_uses_received_date_and_whatsapp_formats():
    from bakery.parser import parse_raw_whatsapp_lines

    raw = (
        "09:02 Anjali: 1 kg chocolate truffle tmrw pickup\n"
        "[20/12/2026, 10:15] Vikram: 1 kg red velvet on fri pickup\n"
        "20/12/2026, 2:30 pm - Neha: 6 cupcakes today pickup\n"
    )
    parsed_msgs = parse_raw_whatsapp_lines(raw, received_date="2026-12-16")
    assert len(parsed_msgs) == 3
    assert parsed_msgs[0].received_date == "2026-12-16"
    assert parsed_msgs[1].received_date == "2026-12-20"
    assert parsed_msgs[2].received_time == "14:30"

    engine = process_messages(parsed_msgs, use_ai=False)
    by_cust = {o.customer: o for o in engine.orders}
    assert by_cust["Anjali"].requested_date == "2026-12-17"
    # Friday relative to Sun 2026-12-20 is 2026-12-25
    assert by_cust["Vikram"].requested_date == "2026-12-25"
    # Same-day relative to 2026-12-20 rejected
    assert by_cust["Neha"].status == OrderStatus.REJECTED.value


def test_gemini_extraction_validation_and_api_failure_fallback(monkeypatch):
    from types import SimpleNamespace
    from bakery.extractor import extract_message

    msg = _msg("M1", "09:15", "Rohit", "need half kg red velvet eggless + 6 cupcakes, deliver to HSR on fri")

    # 1. Valid Gemini response (even if prompt-injected price is ignored by validator)
    class GoodModels:
        def generate_content(self, **kwargs):
            return SimpleNamespace(
                text='{"event_type": "NEW_ORDER", "items": [{"product": "red velvet", "quantity": 0.5, "unit": "kg", "eggless": true, "price": 1}], "requested_date": "2026-12-18", "requested_time": null, "fulfilment_type": "delivery", "delivery_address": "HSR", "payment_amount": null, "payment_method": null, "modify_target_product": null, "modify_new_quantity": null, "inquiry_topic": null, "ambiguity_reasons": []}'
            )

    good_client = SimpleNamespace(models=GoodModels())
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    parsed_ai = extract_message(msg, use_ai=True, client=good_client)
    assert parsed_ai.extraction_source == "gemini:gemini-3.5-flash-lite"
    assert parsed_ai.items[0].product == PRODUCT_RED_VELVET
    assert parsed_ai.items[0].eggless is True
    # Deterministic pricing always overrides any hallucinated/injected price
    assert parsed_ai.items[0].unit_price == Decimal("1050.00")

    # 2. API failure falls back cleanly to deterministic parser
    class FailingModels:
        def generate_content(self, **kwargs):
            raise RuntimeError("Simulated Gemini outage")

    failing_client = SimpleNamespace(models=FailingModels())
    parsed_fb = extract_message(msg, use_ai=True, client=failing_client)
    assert parsed_fb.extraction_source == "deterministic_fallback"
    assert "Simulated Gemini outage" in (parsed_fb.fallback_reason or "")
    assert len(parsed_fb.items) == 2

    # 3. Malformed/invalid AI output falls back cleanly to deterministic parser
    class BadJsonModels:
        def generate_content(self, **kwargs):
            return SimpleNamespace(text='{"event_type": "NEW_ORDER", "items": [{"product": "red velvet", "quantity": -5}]}')

    bad_client = SimpleNamespace(models=BadJsonModels())
    parsed_bad = extract_message(msg, use_ai=True, client=bad_client)
    assert parsed_bad.extraction_source == "deterministic_fallback"
    assert parsed_bad.items[0].quantity == Decimal("0.5")


def test_reply_consolidation_and_handled_state_persistence():
    initial = load_messages(DEFAULT_MESSAGES_PATH)
    engine = process_messages(initial, use_ai=False)
    replies = generate_replies(engine.orders, engine.events)

    # Rohit consolidated into Modification acknowledgement with 12 cupcakes
    rohit_reply = next(r for r in replies if r.customer == "Rohit" and r.category == "Modification acknowledgement")
    assert "12 Cupcake" in rohit_reply.draft_text
    assert "1145.00" in rohit_reply.draft_text

    # Kavya consolidated into Payment acknowledgement with Rs 1000 paid & Rs 1088 due
    kavya_reply = next(r for r in replies if r.customer == "Kavya")
    assert kavya_reply.category == "Payment acknowledgement"
    assert "1000.00" in kavya_reply.draft_text
    assert "1088.00" in kavya_reply.draft_text

    # Kiran rejection offers a later date
    kiran_reply = next(r for r in replies if r.customer == "Kiran")
    assert kiran_reply.category == "Same-day rejection"
    assert "later date" in kiran_reply.draft_text.lower()

    # Mark Kavya's reply Handled; re-running without new events keeps it Handled
    saved_states = {
        kavya_reply.reply_key: {
            "status": "Handled",
            "version_signature": kavya_reply.version_signature,
            "draft_text": kavya_reply.draft_text,
        }
    }
    replies_2 = generate_replies(engine.orders, engine.events, existing_reply_states=saved_states)
    kavya_2 = next(r for r in replies_2 if r.customer == "Kavya")
    assert kavya_2.status == "Handled"

    # New payment event changes version_signature -> automatically becomes Pending again
    extra_msg = _msg("MSG-013", "17:00", "Kavya", "Paid 1088 on GPay")
    engine_after = process_messages(initial + [extra_msg], use_ai=False)
    replies_3 = generate_replies(engine_after.orders, engine_after.events, existing_reply_states=saved_states)
    kavya_3 = next(r for r in replies_3 if r.customer == "Kavya")
    assert kavya_3.status == "Pending"
    assert "Fully paid" in kavya_3.draft_text


def test_required_financial_and_capacity_boundaries():
    from bakery.exports import (
        baking_plan_to_csv,
        bills_to_csv,
        orders_to_csv,
        replies_to_csv,
    )

    # Boundary 1: Discounted delivery subtotal of Rs 1,499.99 incurs Rs 80
    items_1499 = [OrderItem(PRODUCT_BROWNIE, Decimal("1"), "piece", False, Decimal("1499.99"))]
    bill_1499 = calculate_quote_bill("Rohit", items_1499, "delivery")
    assert bill_1499.discounted_subtotal == Decimal("1499.99")
    assert bill_1499.delivery_fee == Decimal("80.00")

    # Boundary 2: Discounted delivery subtotal of Rs 1,500 qualifies for free delivery
    items_1500 = [OrderItem(PRODUCT_BROWNIE, Decimal("1"), "piece", False, Decimal("1500.00"))]
    bill_1500 = calculate_quote_bill("Rohit", items_1500, "delivery")
    assert bill_1500.discounted_subtotal == Decimal("1500.00")
    assert bill_1500.delivery_fee == Decimal("0.00")

    # Boundary 3 & 4: Exactly 4 kg allowed, 4.5 kg triggers capacity conflict
    msgs_cap = [
        _msg("C1", "09:00", "Asha", "2.5 kg chocolate truffle on fri pickup"),
        _msg("C2", "09:15", "Bala", "1.5 kg red velvet on fri pickup"),
        _msg("C3", "09:30", "Chetan", "0.5 kg chocolate truffle on fri pickup"),
    ]
    cap_engine = process_messages(msgs_cap, use_ai=False)
    by_c = {o.customer: o for o in cap_engine.orders}
    assert by_c["Asha"].status == OrderStatus.ACCEPTED.value
    assert by_c["Bala"].status == OrderStatus.ACCEPTED.value
    assert by_c["Chetan"].status == OrderStatus.NEEDS_CAPACITY_REVIEW.value
    assert by_c["Chetan"].requested_date == "2026-12-18"  # Never silently rescheduled

    # Boundary: Payment does not reduce booked revenue; cancellation removes from production & revenue
    msgs_pay_cancel = [
        _msg("P1", "09:00", "Anjali", "1 kg chocolate truffle on sat delivery to Indiranagar"),
        _msg("P2", "09:30", "Anjali", "Paid 500 on GPay"),
    ]
    eng_paid = process_messages(msgs_pay_cancel, use_ai=False)
    rev_paid = summarize_revenue(eng_paid.orders)
    # 800 - 80 (10% discount on items only) + 80 (delivery, discount does not apply to delivery!) = 800
    assert rev_paid["active_revenue"] == Decimal("800.00")
    assert rev_paid["total_collected"] == Decimal("500.00")
    assert rev_paid["total_outstanding"] == Decimal("300.00")

    eng_cancelled = process_messages(
        msgs_pay_cancel + [_msg("P3", "10:00", "Anjali", "cancel my order")],
        use_ai=False,
    )
    rev_canc = summarize_revenue(eng_cancelled.orders)
    assert rev_canc["active_revenue"] == Decimal("0.00")
    assert rev_canc["total_refunds_due"] == Decimal("500.00")
    assert build_baking_plan(eng_cancelled.orders) == []

    # CSV export generation smoke check on sample dataset
    sample_engine = process_messages(load_messages(DEFAULT_MESSAGES_PATH), use_ai=False)
    plans = build_baking_plan(sample_engine.orders)
    replies = generate_replies(sample_engine.orders, sample_engine.events)
    assert "Order ID" in orders_to_csv(sample_engine.orders)
    assert "Final Bill (INR)" in bills_to_csv(sample_engine.orders)
    assert "Remaining Capacity (kg)" in baking_plan_to_csv(plans)
    assert "Suggested Message" in replies_to_csv(replies)


def test_phase7_complete_pricing_validation_capacity_and_reliability():
    from bakery.exports import (
        baking_plan_to_csv,
        bills_to_csv,
        message_audit_to_csv,
        orders_to_csv,
        replies_to_csv,
    )

    # Cupcake combinations: 6->270, 7->320, 10->470, 12->540, 13->590
    assert calculate_cupcake_price(6)[0] == Decimal("270.00")
    assert calculate_cupcake_price(7)[0] == Decimal("320.00")
    assert calculate_cupcake_price(10)[0] == Decimal("470.00")
    assert calculate_cupcake_price(12)[0] == Decimal("540.00")
    assert calculate_cupcake_price(13)[0] == Decimal("590.00")

    # Validation: exactly 24h notice is valid; negative cake & fractional/negative discrete items invalid
    msgs = [
        _msg("V1", "10:00", "Asha", "1 kg chocolate truffle tomorrow 10:00 pickup"),
        _msg("V2", "10:00", "Bala", "-1 kg chocolate truffle on fri pickup"),
        _msg("V3", "10:00", "Chetan", "2.5 brownies on fri pickup"),
        _msg("V4", "10:00", "Deepa", "-3 cupcakes on fri pickup"),
        _msg("V5", "10:00", "Esha", "hello there"),  # unrecognized
    ]
    eng = process_messages(msgs, use_ai=False)
    by_c = {o.customer: o for o in eng.orders}
    assert by_c["Asha"].status == OrderStatus.ACCEPTED.value
    assert by_c["Asha"].notice_verified is True
    assert by_c["Bala"].status == OrderStatus.NEEDS_CLARIFICATION.value
    assert by_c["Chetan"].status == OrderStatus.NEEDS_CLARIFICATION.value
    assert by_c["Deepa"].status == OrderStatus.NEEDS_CLARIFICATION.value
    assert any(
        e.customer == "Esha" and e.event_type == EventType.UNKNOWN.value for e in eng.events
    )

    # Capacity recalculation after modification (2 + 2 = 4 kg -> modify to 3 -> 5 kg conflict)
    mod_cap = [
        _msg("MC1", "09:00", "Ravi", "2 kg chocolate truffle on sat pickup"),
        _msg("MC2", "09:10", "Sita", "2 kg red velvet on sat pickup"),
        _msg("MC3", "09:20", "Sita", "make the red velvet 3 kg"),
    ]
    eng_mod = process_messages(mod_cap, use_ai=False)
    by_mc = {o.customer: o for o in eng_mod.orders}
    assert by_mc["Ravi"].status == OrderStatus.ACCEPTED.value
    assert by_mc["Sita"].status == OrderStatus.NEEDS_CAPACITY_REVIEW.value

    # Empty input never crashes
    empty_eng = process_messages([], use_ai=False)
    assert empty_eng.orders == []
    assert build_baking_plan([]) == []
    assert summarize_revenue([])["active_revenue"] == Decimal("0.00")
    assert "Order ID" in orders_to_csv([])
    assert "Final Bill (INR)" in bills_to_csv([])
    assert "Date" in baking_plan_to_csv([])
    assert "Reply ID" in replies_to_csv([])
    assert "Event ID" in message_audit_to_csv([])


def test_phase6_all_8_baseline_replies_consolidated_and_no_duplicate_confirmation():
    msgs = load_messages(DEFAULT_MESSAGES_PATH)
    engine = process_messages(msgs, use_ai=False)
    replies = generate_replies(engine.orders, engine.events)
    assert len(replies) == 8
    by_cust = {r.customer: r for r in replies}
    assert set(by_cust.keys()) == {
        "Anjali",
        "Rohit",
        "Farhan",
        "Kavya",
        "Sneha",
        "Imran",
        "Divya",
        "Kiran",
    }
    assert "1145.00" in by_cust["Rohit"].draft_text
    assert "1000.00" in by_cust["Kavya"].draft_text and "1088.00" in by_cust["Kavya"].draft_text
    assert "1425.00" in by_cust["Imran"].draft_text
    assert "1520.00" in by_cust["Divya"].draft_text
    assert all(r.is_draft and r.status == "Pending" for r in replies)


def test_phase8_live_update_simulation_sequence_a_through_f(tmp_path):
    from bakery.engine import merge_messages
    from bakery.storage import load_messages as load_m, load_state, save_messages, save_state

    baseline = load_m(DEFAULT_MESSAGES_PATH)

    # Message A: 17:00 Rohit: Paid 500 advance.
    msg_a = _msg("M-A", "17:00", "Rohit", "Paid 500 advance.")
    eng_a = process_messages(baseline + [msg_a], use_ai=False)
    rohit_a = next(o for o in eng_a.orders if o.customer == "Rohit")
    rohit_bill = calculate_order_bill(rohit_a)
    rev_a = summarize_revenue(eng_a.orders)
    assert rohit_bill.final_bill == Decimal("1145.00")
    assert rohit_bill.total_paid == Decimal("500.00")
    assert rohit_bill.outstanding == Decimal("645.00")
    assert rev_a["active_revenue"] == Decimal("6178.00")
    assert rev_a["total_collected"] == Decimal("1500.00")
    assert rev_a["total_outstanding"] == Decimal("4678.00")

    # Message B: 17:10 Priya: I need 0.5 kg chocolate truffle tomorrow evening, pickup.
    msg_b = _msg("M-B", "17:10", "Priya", "I need 0.5 kg chocolate truffle tomorrow evening, pickup.")
    eng_b = process_messages(baseline + [msg_a, msg_b], use_ai=False)
    priya_b = next(o for o in eng_b.orders if o.customer == "Priya")
    assert priya_b.status == OrderStatus.ACCEPTED.value
    assert priya_b.notice_verified is False
    assert calculate_order_bill(priya_b).final_bill == Decimal("400.00")
    plans_b = {p.date: p for p in build_baking_plan(eng_b.orders)}
    assert plans_b["2026-12-17"].total_cake_kg == Decimal("4.0")
    assert plans_b["2026-12-17"].conflict_orders == []
    rev_b = summarize_revenue(eng_b.orders)
    assert rev_b["active_revenue"] == Decimal("6578.00")
    assert rev_b["total_collected"] == Decimal("1500.00")
    assert rev_b["total_outstanding"] == Decimal("5078.00")

    # Message C: 17:20 Arjun: Need 1 kg red velvet tomorrow evening, pickup.
    msg_c = _msg("M-C", "17:20", "Arjun", "Need 1 kg red velvet tomorrow evening, pickup.")
    eng_c = process_messages(baseline + [msg_a, msg_b, msg_c], use_ai=False)
    arjun_c = next(o for o in eng_c.orders if o.customer == "Arjun")
    assert arjun_c.status == OrderStatus.NEEDS_CAPACITY_REVIEW.value
    plans_c = {p.date: p for p in build_baking_plan(eng_c.orders)}
    assert plans_c["2026-12-17"].requested_cake_kg == Decimal("5.0")
    assert plans_c["2026-12-17"].excess_cake_kg == Decimal("1.0")
    assert summarize_revenue(eng_c.orders)["active_revenue"] == Decimal("6578.00")

    # Message D: 17:30 Priya: Please cancel my order.
    msg_d = _msg("M-D", "17:30", "Priya", "Please cancel my order.")
    seq_msgs = baseline + [msg_a, msg_b, msg_c, msg_d]
    eng_d = process_messages(seq_msgs, use_ai=False)
    priya_d = next(o for o in eng_d.orders if o.customer == "Priya")
    arjun_d = next(o for o in eng_d.orders if o.customer == "Arjun")
    assert priya_d.status == OrderStatus.CANCELLED.value
    assert arjun_d.status == OrderStatus.NEEDS_CAPACITY_REVIEW.value
    plans_d = {p.date: p for p in build_baking_plan(eng_d.orders)}
    assert plans_d["2026-12-17"].total_cake_kg == Decimal("3.5")
    assert plans_d["2026-12-17"].requested_cake_kg == Decimal("4.5")
    assert plans_d["2026-12-17"].excess_cake_kg == Decimal("0.5")
    assert summarize_revenue(eng_d.orders)["active_revenue"] == Decimal("6178.00")

    # Message E: Re-import exact same test messages -> idempotent
    merged_e, added_e, skipped_e = merge_messages(seq_msgs, [msg_a, msg_b, msg_c, msg_d])
    assert len(added_e) == 0 and len(skipped_e) == 4
    eng_e = process_messages(merged_e, use_ai=False)
    assert summarize_revenue(eng_e.orders) == summarize_revenue(eng_d.orders)

    # Message F: Persist and reload (simulating app restart)
    m_path = tmp_path / "messages_history.json"
    s_path = tmp_path / "state.json"
    save_messages(merged_e, m_path)
    save_state(eng_e, merged_e, s_path)
    reloaded_msgs = load_m(m_path)
    eng_f = process_messages(reloaded_msgs, use_ai=False)
    saved_f = load_state(s_path)
    assert summarize_revenue(eng_f.orders) == summarize_revenue(eng_d.orders)
    assert saved_f["revenue_summary"]["active_revenue"] == "6178.00"
    assert saved_f["revenue_summary"]["total_collected"] == "1500.00"
    assert saved_f["revenue_summary"]["total_outstanding"] == "4678.00"


def test_capacity_conflict_details_before_after_and_submission_bundle(tmp_path):
    from bakery.diff import compute_before_after_summary
    from bakery.exports import message_audit_to_csv
    from bakery.storage import load_messages as load_m, load_state, save_messages, save_state
    from bakery.submission import generate_submission_bundle

    baseline = load_m(DEFAULT_MESSAGES_PATH)
    before_engine = process_messages(baseline, use_ai=False)
    before_replies = generate_replies(before_engine.orders, before_engine.events)

    # Add a new order that pushes Thu 17 Dec from 3.5 kg to 5.0 kg (excess 1.0 kg)
    extra = _msg("MSG-013", "17:00", "Vikram", "1.5 kg chocolate truffle tmrw 5pm pickup")
    after_msgs = baseline + [extra]
    after_engine = process_messages(after_msgs, use_ai=False)
    after_replies = generate_replies(after_engine.orders, after_engine.events)

    plans = {p.date: p for p in build_baking_plan(after_engine.orders)}
    thu = plans["2026-12-17"]
    assert thu.total_cake_kg == Decimal("3.5")
    assert thu.requested_cake_kg == Decimal("5.0")
    assert thu.excess_cake_kg == Decimal("1.0")
    assert len(thu.accepted_cake_orders) == 2
    assert len(thu.conflict_orders) == 1
    # Fri 18 Dec has 0.5 kg used, so 1.5 kg fits (total 2.0 <= 4.0) and meets 24h notice
    assert thu.suggested_alternatives.get("ORD-008") == "2026-12-18"

    diff_rows = compute_before_after_summary(before_engine, after_engine, before_replies, after_replies)
    diff_map = {r["Metric"]: r for r in diff_rows}
    assert diff_map["Capacity conflicts"]["Previous Value"] == "0"
    assert diff_map["Capacity conflicts"]["Updated Value"] == "1"

    # Persistence round-trip across reopen
    msg_file = tmp_path / "messages.json"
    state_file = tmp_path / "state.json"
    save_messages(after_msgs, msg_file)
    save_state(after_engine, after_msgs, state_file)
    reloaded_msgs = load_m(msg_file)
    reloaded_state = load_state(state_file)
    assert len(reloaded_msgs) == 13
    assert len(reloaded_state["orders"]) == len(after_engine.orders)
    assert "Extracted Intent" in message_audit_to_csv(after_engine.events)

    # Submission bundle check
    sub_dir = generate_submission_bundle(output_dir=tmp_path / "submission")
    expected_files = {
        "orders.csv",
        "bills_and_dues.csv",
        "baking_plan.csv",
        "customer_replies.csv",
        "message_audit.csv",
        "PLAN.md",
        "README.md",
        "FINAL_REPORT.md",
    }
    assert expected_files.issubset({p.name for p in sub_dir.iterdir()})
