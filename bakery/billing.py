"""Deterministic financial and billing engine for Meera's Bakery OS."""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Iterable

from bakery.config import (
    CAKE_BASE_PRICES_PER_KG,
    CUPCAKE_BOX_PRICE,
    CUPCAKE_BOX_SIZE,
    CUPCAKE_SINGLE_PRICE,
    DELIVERY_FEE,
    EGGLESS_SURCHARGE_PER_KG,
    FREE_DELIVERY_THRESHOLD,
    PRODUCT_CUPCAKE,
    REPEAT_DISCOUNT_CUSTOMERS,
    REPEAT_DISCOUNT_RATE,
    UNIT_PRICES,
    OrderStatus,
)
from bakery.models import BillBreakdown, Order, OrderItem, PaymentRecord

TWO_PLACES = Decimal("0.01")


def money(value: Decimal | int | float | str) -> Decimal:
    """Quantize a monetary amount to 2 decimal places (paise precision)."""
    return Decimal(str(value)).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def get_customer_discount_rate(customer: str) -> Decimal:
    """Return 10% discount rate for eligible repeat customers (case-insensitive)."""
    if customer.strip().lower() in REPEAT_DISCOUNT_CUSTOMERS:
        return REPEAT_DISCOUNT_RATE
    return Decimal("0.00")


def get_unit_price(product: str, eggless: bool = False) -> Decimal:
    """Return deterministic unit price for a product."""
    if product in CAKE_BASE_PRICES_PER_KG:
        base = CAKE_BASE_PRICES_PER_KG[product]
        return base + (EGGLESS_SURCHARGE_PER_KG if eggless else Decimal("0.00"))
    if product in UNIT_PRICES:
        return UNIT_PRICES[product]
    raise ValueError(f"Unknown product: {product}")


def calculate_cupcake_price(quantity: int) -> tuple[Decimal, int, int]:
    """Use cheapest valid combination of 6-piece boxes (Rs 270) and singles (Rs 50)."""
    if quantity < 0:
        raise ValueError("Cupcake quantity cannot be negative")
    number_of_boxes = quantity // CUPCAKE_BOX_SIZE
    individual_cupcakes = quantity % CUPCAKE_BOX_SIZE
    price = money(
        Decimal(number_of_boxes) * CUPCAKE_BOX_PRICE
        + Decimal(individual_cupcakes) * CUPCAKE_SINGLE_PRICE
    )
    return price, number_of_boxes, individual_cupcakes


def calculate_item_price(item: OrderItem) -> Decimal:
    """Calculate total price for a single OrderItem."""
    if item.product == PRODUCT_CUPCAKE:
        qty_int = int(item.quantity)
        if Decimal(qty_int) != item.quantity:
            raise ValueError("Cupcake quantity must be a whole number")
        price, _, _ = calculate_cupcake_price(qty_int)
        return price

    unit_price = item.unit_price if item.unit_price > 0 else get_unit_price(
        item.product, item.eggless
    )
    return money(unit_price * item.quantity)


def calculate_quote_bill(
    customer: str,
    items: Iterable[OrderItem],
    fulfilment_type: str | None,
    payment_records: Iterable[PaymentRecord] = (),
) -> BillBreakdown:
    """Calculate full itemized bill, discount, delivery, and payment balance."""
    item_list = list(items)
    cupcake_boxes = 0
    cupcake_singles = 0
    item_subtotal = Decimal("0.00")

    for item in item_list:
        if item.product == PRODUCT_CUPCAKE:
            qty_int = int(item.quantity)
            price, boxes, singles = calculate_cupcake_price(qty_int)
            cupcake_boxes += boxes
            cupcake_singles += singles
            item_subtotal += price
        else:
            item_subtotal += calculate_item_price(item)

    item_subtotal = money(item_subtotal)
    discount_rate = get_customer_discount_rate(customer)
    discount_amount = money(item_subtotal * discount_rate)
    discounted_subtotal = money(item_subtotal - discount_amount)

    if fulfilment_type == "pickup" or fulfilment_type is None or item_subtotal == Decimal("0.00"):
        delivery_fee = Decimal("0.00")
    elif discounted_subtotal >= FREE_DELIVERY_THRESHOLD:
        delivery_fee = Decimal("0.00")
    else:
        delivery_fee = DELIVERY_FEE

    payment_list = list(payment_records)
    final_bill = money(discounted_subtotal + delivery_fee)
    verified_paid = money(
        sum(
            (p.amount for p in payment_list if getattr(p, "verification_status", "Customer-Reported") == "Verified"),
            Decimal("0.00"),
        )
    )
    reported_paid = money(
        sum(
            (p.amount for p in payment_list if getattr(p, "verification_status", "Customer-Reported") != "Verified"),
            Decimal("0.00"),
        )
    )
    total_paid = money(verified_paid + reported_paid)

    if total_paid <= final_bill:
        outstanding = money(final_bill - total_paid)
        overpayment = Decimal("0.00")
    else:
        outstanding = Decimal("0.00")
        overpayment = money(total_paid - final_bill)

    return BillBreakdown(
        item_subtotal=item_subtotal,
        discount_rate=discount_rate,
        discount_amount=discount_amount,
        discounted_subtotal=discounted_subtotal,
        delivery_fee=delivery_fee,
        final_bill=final_bill,
        total_paid=total_paid,
        verified_paid=verified_paid,
        reported_paid=reported_paid,
        outstanding=outstanding,
        overpayment=overpayment,
        refund_due=overpayment,
        cupcake_boxes=cupcake_boxes,
        cupcake_singles=cupcake_singles,
    )


def calculate_order_bill(order: Order) -> BillBreakdown:
    """Calculate bill respecting order status (cancelled/rejected/clarification have 0 active bill)."""
    verified_paid = money(
        sum(
            (p.amount for p in order.payment_records if p.verification_status == "Verified"),
            Decimal("0.00"),
        )
    )
    reported_paid = money(
        sum(
            (p.amount for p in order.payment_records if p.verification_status != "Verified"),
            Decimal("0.00"),
        )
    )
    total_paid = money(verified_paid + reported_paid)

    if order.status in {
        OrderStatus.CANCELLED.value,
        OrderStatus.REJECTED.value,
        OrderStatus.NEEDS_CLARIFICATION.value,
    }:
        return BillBreakdown(
            item_subtotal=Decimal("0.00"),
            discount_rate=get_customer_discount_rate(order.customer),
            discount_amount=Decimal("0.00"),
            discounted_subtotal=Decimal("0.00"),
            delivery_fee=Decimal("0.00"),
            final_bill=Decimal("0.00"),
            total_paid=total_paid,
            verified_paid=verified_paid,
            reported_paid=reported_paid,
            outstanding=Decimal("0.00"),
            overpayment=Decimal("0.00"),
            refund_due=total_paid,
            cupcake_boxes=0,
            cupcake_singles=0,
        )

    return calculate_quote_bill(
        customer=order.customer,
        items=order.items,
        fulfilment_type=order.fulfilment_type,
        payment_records=order.payment_records,
    )


def summarize_revenue(orders: Iterable[Order]) -> dict[str, Decimal]:
    """Summarize active booked revenue, discounts, delivery fees, reported/verified payments, and dues."""
    active_order_count = 0
    total_item_subtotal = Decimal("0.00")
    total_discounts = Decimal("0.00")
    total_delivery_fees = Decimal("0.00")
    active_revenue = Decimal("0.00")
    total_collected = Decimal("0.00")
    total_verified_paid = Decimal("0.00")
    total_reported_paid = Decimal("0.00")
    total_outstanding = Decimal("0.00")
    total_overpayment = Decimal("0.00")
    total_refunds_due = Decimal("0.00")

    for order in orders:
        bill = calculate_order_bill(order)
        total_collected += bill.total_paid
        total_verified_paid += bill.verified_paid
        total_reported_paid += bill.reported_paid
        total_refunds_due += bill.refund_due
        if order.status == OrderStatus.ACCEPTED.value:
            active_order_count += 1
            total_item_subtotal += bill.item_subtotal
            total_discounts += bill.discount_amount
            total_delivery_fees += bill.delivery_fee
            active_revenue += bill.final_bill
            total_outstanding += bill.outstanding
            total_overpayment += bill.overpayment

    return {
        "active_order_count": Decimal(active_order_count),
        "total_item_subtotal": money(total_item_subtotal),
        "total_discounts": money(total_discounts),
        "total_delivery_fees": money(total_delivery_fees),
        "active_revenue": money(active_revenue),
        "total_collected": money(total_collected),
        "total_verified_paid": money(total_verified_paid),
        "total_reported_paid": money(total_reported_paid),
        "total_outstanding": money(total_outstanding),
        "total_overpayment": money(total_overpayment),
        "total_refunds_due": money(total_refunds_due),
    }
