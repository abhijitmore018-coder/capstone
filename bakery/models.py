"""Data models for Meera's Bakery OS."""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from typing import Any, Optional


def _dec_str(value: Decimal) -> str:
    """Serialize Decimal cleanly without trailing scientific notation."""
    normalized = value.normalize()
    return format(normalized, "f") if "." in str(normalized) else str(normalized)


@dataclass
class Message:
    message_id: str
    received_date: str  # YYYY-MM-DD
    received_time: str  # HH:MM
    customer: str
    original_text: str
    extracted_override: Optional[dict[str, Any]] = None

    def fingerprint(self) -> str:
        """Stable content+timestamp fingerprint for idempotent batch imports."""
        normalized_text = " ".join(self.original_text.strip().split())
        canonical = (
            f"{self.received_date}|{self.received_time}|"
            f"{self.customer.strip().lower()}|{normalized_text}"
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "message_id": self.message_id,
            "received_date": self.received_date,
            "received_time": self.received_time,
            "customer": self.customer,
            "original_text": self.original_text,
        }
        if self.extracted_override is not None:
            data["extracted_override"] = self.extracted_override
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Message":
        return cls(
            message_id=str(data["message_id"]),
            received_date=str(data["received_date"]),
            received_time=str(data["received_time"]),
            customer=str(data["customer"]).strip(),
            original_text=str(data["original_text"]),
            extracted_override=data.get("extracted_override"),
        )


@dataclass
class OrderItem:
    product: str
    quantity: Decimal
    unit: str  # "kg", "piece", "jar"
    eggless: bool = False
    unit_price: Decimal = Decimal("0.00")

    def to_dict(self) -> dict[str, Any]:
        return {
            "product": self.product,
            "quantity": _dec_str(self.quantity),
            "unit": self.unit,
            "eggless": self.eggless,
            "unit_price": _dec_str(self.unit_price),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "OrderItem":
        return cls(
            product=str(data["product"]),
            quantity=Decimal(str(data["quantity"])),
            unit=str(data["unit"]),
            eggless=bool(data.get("eggless", False)),
            unit_price=Decimal(str(data.get("unit_price", "0.00"))),
        )


@dataclass
class PaymentRecord:
    payment_id: str
    amount: Decimal
    method: str
    received_at: str
    source_message_id: str
    verification_status: str = "Customer-Reported"  # "Customer-Reported" or "Verified"
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "payment_id": self.payment_id,
            "amount": _dec_str(self.amount),
            "method": self.method,
            "received_at": self.received_at,
            "source_message_id": self.source_message_id,
            "verification_status": self.verification_status,
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PaymentRecord":
        return cls(
            payment_id=str(data["payment_id"]),
            amount=Decimal(str(data["amount"])),
            method=str(data.get("method", "Unknown")),
            received_at=str(data["received_at"]),
            source_message_id=str(data["source_message_id"]),
            verification_status=str(data.get("verification_status", "Customer-Reported")),
            notes=str(data.get("notes", "")),
        )


@dataclass
class BillBreakdown:
    item_subtotal: Decimal
    discount_rate: Decimal
    discount_amount: Decimal
    discounted_subtotal: Decimal
    delivery_fee: Decimal
    final_bill: Decimal
    total_paid: Decimal
    verified_paid: Decimal
    reported_paid: Decimal
    outstanding: Decimal
    overpayment: Decimal
    refund_due: Decimal
    cupcake_boxes: int = 0
    cupcake_singles: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "item_subtotal": _dec_str(self.item_subtotal),
            "discount_rate": _dec_str(self.discount_rate),
            "discount_amount": _dec_str(self.discount_amount),
            "discounted_subtotal": _dec_str(self.discounted_subtotal),
            "delivery_fee": _dec_str(self.delivery_fee),
            "final_bill": _dec_str(self.final_bill),
            "total_paid": _dec_str(self.total_paid),
            "verified_paid": _dec_str(self.verified_paid),
            "reported_paid": _dec_str(self.reported_paid),
            "outstanding": _dec_str(self.outstanding),
            "overpayment": _dec_str(self.overpayment),
            "refund_due": _dec_str(self.refund_due),
            "cupcake_boxes": self.cupcake_boxes,
            "cupcake_singles": self.cupcake_singles,
        }


@dataclass
class Order:
    order_id: str
    customer: str
    items: list[OrderItem] = field(default_factory=list)
    requested_date: Optional[str] = None
    requested_time: Optional[str] = None
    fulfilment_type: Optional[str] = None  # "pickup" or "delivery"
    delivery_address: Optional[str] = None
    status: str = "Accepted"
    payment_records: list[PaymentRecord] = field(default_factory=list)
    source_message_ids: list[str] = field(default_factory=list)
    duplicate_message_ids: list[str] = field(default_factory=list)
    clarification_notes: list[str] = field(default_factory=list)
    notice_verified: bool = True
    created_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "order_id": self.order_id,
            "customer": self.customer,
            "items": [item.to_dict() for item in self.items],
            "requested_date": self.requested_date,
            "requested_time": self.requested_time,
            "fulfilment_type": self.fulfilment_type,
            "delivery_address": self.delivery_address,
            "status": self.status,
            "payment_records": [p.to_dict() for p in self.payment_records],
            "source_message_ids": list(self.source_message_ids),
            "duplicate_message_ids": list(self.duplicate_message_ids),
            "clarification_notes": list(self.clarification_notes),
            "notice_verified": self.notice_verified,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Order":
        return cls(
            order_id=str(data["order_id"]),
            customer=str(data["customer"]),
            items=[OrderItem.from_dict(i) for i in data.get("items", [])],
            requested_date=data.get("requested_date"),
            requested_time=data.get("requested_time"),
            fulfilment_type=data.get("fulfilment_type"),
            delivery_address=data.get("delivery_address"),
            status=str(data.get("status", "Accepted")),
            payment_records=[
                PaymentRecord.from_dict(p) for p in data.get("payment_records", [])
            ],
            source_message_ids=list(data.get("source_message_ids", [])),
            duplicate_message_ids=list(data.get("duplicate_message_ids", [])),
            clarification_notes=list(data.get("clarification_notes", [])),
            notice_verified=bool(data.get("notice_verified", True)),
            created_at=str(data.get("created_at", "")),
            updated_at=str(data.get("updated_at", "")),
        )


@dataclass
class EventRecord:
    event_id: str
    message_id: str
    timestamp: str
    customer: str
    event_type: str
    order_id: Optional[str]
    summary: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "EventRecord":
        return cls(
            event_id=str(data["event_id"]),
            message_id=str(data["message_id"]),
            timestamp=str(data["timestamp"]),
            customer=str(data["customer"]),
            event_type=str(data["event_type"]),
            order_id=data.get("order_id"),
            summary=str(data["summary"]),
            details=dict(data.get("details", {})),
        )


@dataclass
class ParsedMessage:
    message: Message
    event_type: str
    items: list[OrderItem] = field(default_factory=list)
    requested_date: Optional[str] = None
    requested_time: Optional[str] = None
    fulfilment_type: Optional[str] = None
    delivery_address: Optional[str] = None
    payment_amount: Optional[Decimal] = None
    payment_method: Optional[str] = None
    modify_target_product: Optional[str] = None
    modify_new_quantity: Optional[Decimal] = None
    ambiguity_reasons: list[str] = field(default_factory=list)
    inquiry_topic: Optional[str] = None
    extraction_source: str = "deterministic"
    fallback_reason: Optional[str] = None
    allow_duplicate: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_type": self.event_type,
            "items": [i.to_dict() for i in self.items],
            "requested_date": self.requested_date,
            "requested_time": self.requested_time,
            "fulfilment_type": self.fulfilment_type,
            "delivery_address": self.delivery_address,
            "payment_amount": _dec_str(self.payment_amount) if self.payment_amount is not None else None,
            "payment_method": self.payment_method,
            "modify_target_product": self.modify_target_product,
            "modify_new_quantity": _dec_str(self.modify_new_quantity)
            if self.modify_new_quantity is not None
            else None,
            "ambiguity_reasons": list(self.ambiguity_reasons),
            "inquiry_topic": self.inquiry_topic,
            "extraction_source": self.extraction_source,
            "fallback_reason": self.fallback_reason,
            "allow_duplicate": self.allow_duplicate,
        }
