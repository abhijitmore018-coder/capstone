"""Deterministic WhatsApp message parser for Meera's Bakery OS."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Optional

from bakery.billing import get_unit_price
from bakery.config import (
    PRODUCT_BROWNIE,
    PRODUCT_CHOCOLATE_TRUFFLE,
    PRODUCT_COOKIE_JAR,
    PRODUCT_CUPCAKE,
    PRODUCT_RED_VELVET,
    EventType,
)
from bakery.models import Message, OrderItem, ParsedMessage

WEEKDAY_MAP = {
    "mon": 0,
    "monday": 0,
    "tue": 1,
    "tues": 1,
    "tuesday": 1,
    "wed": 2,
    "wednesday": 2,
    "thu": 3,
    "thur": 3,
    "thurs": 3,
    "thursday": 3,
    "fri": 4,
    "friday": 4,
    "sat": 5,
    "saturday": 5,
    "sun": 6,
    "sunday": 6,
}

WORD_NUMBERS = {
    "a": Decimal("1"),
    "an": Decimal("1"),
    "one": Decimal("1"),
    "two": Decimal("2"),
    "three": Decimal("3"),
    "four": Decimal("4"),
    "five": Decimal("5"),
    "six": Decimal("6"),
    "seven": Decimal("7"),
    "eight": Decimal("8"),
    "nine": Decimal("9"),
    "ten": Decimal("10"),
    "eleven": Decimal("11"),
    "twelve": Decimal("12"),
    "half": Decimal("0.5"),
    "quarter": Decimal("0.25"),
}

RAW_LINE_PATTERN = re.compile(
    r"^\s*(?:\d+\.\s*)?(\d{1,2}:\d{2})\s+([A-Za-z][A-Za-z\s.'-]{0,40}?):\s*(.+?)\s*$"
)
WHATSAPP_EXPORT_PATTERN = re.compile(
    r"^\s*\[?(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}),?\s+(\d{1,2}:\d{2})(?:\s*(am|pm))?\]?\s*(?:-\s*)?([A-Za-z][A-Za-z\s.'-]{0,40}?):\s*(.+?)\s*$",
    flags=re.IGNORECASE,
)


def _normalize_export_date(date_token: str) -> str:
    """Convert DD/MM/YYYY or DD-MM-YY to ISO YYYY-MM-DD."""
    parts = re.split(r"[/-]", date_token.strip())
    day, month, year = int(parts[0]), int(parts[1]), int(parts[2])
    if year < 100:
        year += 2000
    return date(year, month, day).isoformat()


def _normalize_hhmm(time_token: str, meridiem: Optional[str] = None) -> str:
    hour_s, minute_s = time_token.split(":")
    hour, minute = int(hour_s), int(minute_s)
    if meridiem:
        m = meridiem.lower()
        if m == "pm" and hour != 12:
            hour += 12
        elif m == "am" and hour == 12:
            hour = 0
    return f"{hour:02d}:{minute:02d}"


def parse_raw_whatsapp_lines(
    raw_text: str, received_date: str, start_index: int = 1
) -> list[Message]:
    """Parse pasted WhatsApp lines into Message objects across common formats.

    Supports:
    - '09:02 Anjali: Hi Meera...'
    - '1. 09:02 Anjali: Hi Meera...'
    - '[16/12/2026, 09:02] Anjali: Hi Meera...'
    - '16/12/2026, 9:02 am - Anjali: Hi Meera...'
    """
    messages: list[Message] = []
    idx = start_index
    for line in raw_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue

        msg_date = received_date
        norm_time: Optional[str] = None
        customer: Optional[str] = None
        body: Optional[str] = None

        export_match = WHATSAPP_EXPORT_PATTERN.match(stripped)
        if export_match:
            d_tok, t_tok, meridiem, cust, msg_body = export_match.groups()
            msg_date = _normalize_export_date(d_tok)
            norm_time = _normalize_hhmm(t_tok, meridiem)
            customer, body = cust, msg_body
        else:
            match = RAW_LINE_PATTERN.match(stripped)
            if match:
                t_tok, cust, msg_body = match.groups()
                norm_time = _normalize_hhmm(t_tok)
                customer, body = cust, msg_body

        if norm_time is None or customer is None or body is None:
            continue

        draft = Message(
            message_id=f"MSG-{idx:03d}",
            received_date=msg_date,
            received_time=norm_time,
            customer=customer.strip(),
            original_text=body.strip(),
        )
        # Use stable deterministic ID for newly imported lines when start_index > 12 or non-sample
        messages.append(draft)
        idx += 1
    return messages


def _parse_quantity_token(text: str) -> Optional[Decimal]:
    """Extract numeric or word-based quantity preceding a product mention."""
    lower = re.sub(r"\s+", " ", text.lower().strip())
    if "one and a half" in lower or "1 and a half" in lower or "1.5" in lower:
        return Decimal("1.5")
    if "two and a half" in lower or "2 and a half" in lower:
        return Decimal("2.5")
    if "half" in lower:
        return Decimal("0.5")
    if "quarter" in lower:
        return Decimal("0.25")

    num_match = re.search(r"(-?\d+(?:\.\d+)?)\s*(?:kg|kgs|kilo|kilos)?\b", lower)
    if num_match:
        return Decimal(num_match.group(1))

    for word, val in WORD_NUMBERS.items():
        if re.search(rf"\b{re.escape(word)}\b", lower):
            return val
    return None


def _extract_cake_items(clause: str) -> tuple[list[OrderItem], list[str]]:
    """Extract cake items from a clause; return items and ambiguity notes."""
    lower = clause.lower()
    items: list[OrderItem] = []
    ambiguities: list[str] = []

    eggless = "eggless" in lower
    product: Optional[str] = None
    if re.search(r"\b(?:choco(?:late)?\s*truffle|chocolate\s+cake|choco\s+cake)\b", lower):
        product = PRODUCT_CHOCOLATE_TRUFFLE
    elif re.search(r"\bred\s*velvet\b", lower):
        product = PRODUCT_RED_VELVET

    if product is None:
        if re.search(r"\b(?:kg|kgs|kilo|kilos|cake)\b", lower):
            ambiguities.append(f"Unrecognized or unspecified cake flavor in: '{clause.strip()}'")
        return items, ambiguities

    qty_match = re.search(
        r"((?:-?\d+(?:\.\d+)?|one\s+and\s+a\s+half|two\s+and\s+a\s+half|half|quarter|one|two|three|four|five|six|seven|eight|nine|ten))\s*(?:kg|kgs|kilo|kilos)?\s*(?:of\s+)?(?:eggless\s+)?(?:choco(?:late)?\s*truffle|chocolate\s+cake|choco\s+cake|red\s*velvet)",
        lower,
    )
    qty: Optional[Decimal] = None
    if qty_match:
        qty = _parse_quantity_token(qty_match.group(1))
    else:
        kg_match = re.search(
            r"(-?\d+(?:\.\d+)?|one\s+and\s+a\s+half|two\s+and\s+a\s+half|half|quarter)\s*(?:kg|kgs|kilo|kilos)",
            lower,
        )
        if kg_match:
            qty = _parse_quantity_token(kg_match.group(1))

    if qty is None:
        ambiguities.append(f"Missing cake weight (kg) for {product}")
        return items, ambiguities

    items.append(
        OrderItem(
            product=product,
            quantity=qty,
            unit="kg",
            eggless=eggless,
            unit_price=get_unit_price(product, eggless=eggless),
        )
    )
    return items, ambiguities


def _extract_non_cake_items(clause: str) -> list[OrderItem]:
    """Extract brownies, cupcakes, and cookie jars from a clause."""
    lower = clause.lower()
    items: list[OrderItem] = []

    patterns = [
        (
            PRODUCT_BROWNIE,
            "piece",
            r"(?:^|\s)(-?\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+(?:piece(?:s)?\s+of\s+)?brownies?",
        ),
        (
            PRODUCT_CUPCAKE,
            "piece",
            r"(?:^|\s)(-?\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+(?:piece(?:s)?\s+of\s+)?cup\s*cakes?",
        ),
        (
            PRODUCT_COOKIE_JAR,
            "jar",
            r"(?:^|\s)(-?\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+cookie\s*jars?",
        ),
    ]

    for product, unit, pattern in patterns:
        for match in re.finditer(pattern, lower):
            qty = _parse_quantity_token(match.group(1))
            if qty is not None:
                items.append(
                    OrderItem(
                        product=product,
                        quantity=qty,
                        unit=unit,
                        eggless=False,
                        unit_price=get_unit_price(product),
                    )
                )

    box_match = re.search(
        r"(\d+|a|one|two|three|four)\s+box(?:es)?\s+(?:of\s+)?(?:6\s+|six\s+)?cup\s*cakes?",
        lower,
    )
    if box_match:
        boxes = _parse_quantity_token(box_match.group(1))
        if boxes is not None and boxes > 0:
            items.append(
                OrderItem(
                    product=PRODUCT_CUPCAKE,
                    quantity=boxes * Decimal("6"),
                    unit="piece",
                    eggless=False,
                    unit_price=get_unit_price(PRODUCT_CUPCAKE),
                )
            )

    return items


def _extract_items(text: str) -> tuple[list[OrderItem], list[str]]:
    """Extract all OrderItems from message text."""
    clauses = re.split(
        r"[+&,\n]|(?<!\d)\.(?!\d)|\band\b|\balso\b", text, flags=re.IGNORECASE
    )
    # Rejoin 'one and a half' if split by 'and'
    merged_clauses: list[str] = []
    skip_next = False
    for i, clause in enumerate(clauses):
        if skip_next:
            skip_next = False
            continue
        if (
            i + 1 < len(clauses)
            and clause.strip().lower().endswith(("one", "two"))
            and clauses[i + 1].strip().lower().startswith("a half")
        ):
            merged_clauses.append(f"{clause} and {clauses[i + 1]}")
            skip_next = True
        else:
            merged_clauses.append(clause)

    all_items: list[OrderItem] = []
    ambiguities: list[str] = []

    for clause in merged_clauses:
        if not clause.strip():
            continue
        cake_items, cake_amb = _extract_cake_items(clause)
        all_items.extend(cake_items)
        ambiguities.extend(cake_amb)
        all_items.extend(_extract_non_cake_items(clause))

    return all_items, ambiguities


def _extract_requested_date(text: str, received_date_str: str) -> Optional[str]:
    """Resolve relative/weekday/explicit dates into ISO YYYY-MM-DD."""
    base_date = date.fromisoformat(received_date_str)
    lower = text.lower()

    if re.search(r"\btoday\b", lower):
        return base_date.isoformat()
    if re.search(r"\bday\s+after\s+tomorrow\b", lower):
        return (base_date + timedelta(days=2)).isoformat()
    if re.search(r"\b(?:tomorrow|tmrw|tmr)\b", lower):
        return (base_date + timedelta(days=1)).isoformat()

    iso_match = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", lower)
    if iso_match:
        return iso_match.group(1)

    dmy_match = re.search(r"\b(\d{1,2})\s+(dec|december|jan|january|nov|november)\b", lower)
    if dmy_match:
        day_num = int(dmy_match.group(1))
        month_str = dmy_match.group(2)[:3]
        month_map = {"nov": 11, "dec": 12, "jan": 1}
        month_num = month_map[month_str]
        year_num = base_date.year + (1 if month_num < base_date.month else 0)
        return date(year_num, month_num, day_num).isoformat()

    for token, target_weekday in WEEKDAY_MAP.items():
        if re.search(rf"\b{token}\b", lower):
            days_ahead = (target_weekday - base_date.weekday()) % 7
            if days_ahead == 0:
                days_ahead = 7
            return (base_date + timedelta(days=days_ahead)).isoformat()

    return None


def _extract_requested_time(text: str) -> Optional[str]:
    """Extract explicit clock time (HH:MM) or vague period if stated."""
    lower = text.lower()
    time_match = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", lower)
    if time_match:
        hour = int(time_match.group(1))
        minute = int(time_match.group(2) or "0")
        meridiem = time_match.group(3)
        if meridiem == "pm" and hour != 12:
            hour += 12
        elif meridiem == "am" and hour == 12:
            hour = 0
        return f"{hour:02d}:{minute:02d}"

    twenty_four = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", lower)
    if twenty_four:
        return f"{int(twenty_four.group(1)):02d}:{int(twenty_four.group(2)):02d}"

    for period in ("morning", "afternoon", "evening", "night"):
        if re.search(rf"\b{period}\b", lower):
            return period

    return None


def _extract_fulfilment(text: str) -> tuple[Optional[str], Optional[str]]:
    """Extract fulfilment_type ('pickup' or 'delivery') and delivery_address."""
    lower = text.lower()
    if re.search(r"\b(?:pick\s*up|pickup|collect)\b", lower):
        return "pickup", None

    if re.search(r"\b(?:deliver|delivery)\b", lower):
        addr_match = re.search(
            r"\bto\s+([A-Za-z0-9\s'-]+?)(?=,?\s+(?:on|by|for|at|tmrw|tomorrow|today|mon|tue|wed|thu|fri|sat|sun)\b|[.!?]|$)",
            text,
            flags=re.IGNORECASE,
        )
        address: Optional[str] = None
        if addr_match:
            candidate = addr_match.group(1).strip(" ,.")
            # Guard against matching non-address phrases
            if candidate and candidate.lower() not in {"you", "me", "us"}:
                address = candidate
        return "delivery", address

    return None, None


def _detect_payment(text: str) -> tuple[Optional[Decimal], Optional[str]]:
    """Detect payment amount and method from message text."""
    lower = text.lower()
    if not re.search(r"\b(?:paid|pay|payment|advance|gpay|upi|phonepe|paytm|transferred|sent)\b", lower):
        return None, None

    amount_match = re.search(r"(?:rs\.?|inr|₹)?\s*(\d+(?:\.\d{1,2})?)", lower)
    if not amount_match:
        return None, None

    amount = Decimal(amount_match.group(1))
    method = "Unknown"
    for candidate, label in (
        ("gpay", "GPay"),
        ("google pay", "GPay"),
        ("phonepe", "PhonePe"),
        ("paytm", "Paytm"),
        ("upi", "UPI"),
        ("cash", "Cash"),
        ("bank", "Bank Transfer"),
        ("neft", "Bank Transfer"),
        ("imps", "Bank Transfer"),
    ):
        if candidate in lower:
            method = label
            break
    return amount, method


def _detect_modification(text: str) -> tuple[Optional[str], Optional[Decimal]]:
    """Detect product and new quantity in modification messages."""
    lower = text.lower()
    if not re.search(
        r"\b(?:make\s+(?:the|it)|change\s+(?:the|my)|update\s+(?:the|my)|not\s+\d+|instead\s+of)\b",
        lower,
    ):
        return None, None

    product: Optional[str] = None
    if "cupcake" in lower or "cup cake" in lower:
        product = PRODUCT_CUPCAKE
    elif "brownie" in lower:
        product = PRODUCT_BROWNIE
    elif "cookie jar" in lower:
        product = PRODUCT_COOKIE_JAR
    elif "red velvet" in lower:
        product = PRODUCT_RED_VELVET
    elif "choco" in lower:
        product = PRODUCT_CHOCOLATE_TRUFFLE

    qty_match = re.search(
        r"(?:make\s+(?:the\s+(?:[a-z]+\s+){1,3}|it\s+)?|change\s+(?:the\s+(?:[a-z]+\s+){1,3}|it\s+)?to\s+|update\s+(?:the\s+(?:[a-z]+\s+){1,3}|it\s+)?to\s+|to\s+)(\d+(?:\.\d+)?|half|one\s+and\s+a\s+half)",
        lower,
    )
    new_qty: Optional[Decimal] = None
    if qty_match:
        new_qty = _parse_quantity_token(qty_match.group(1))
    else:
        nums = re.findall(r"\b(\d+(?:\.\d+)?)\b", lower)
        if nums:
            new_qty = Decimal(nums[0])

    return product, new_qty


def parse_message(message: Message) -> ParsedMessage:
    """Parse a raw Message into structured intent, items, dates, and flags."""
    text = message.original_text.strip()
    lower = text.lower()

    # 1. Cancellation
    if re.search(r"\b(?:cancel|cancelled|cancelling)\b", lower):
        return ParsedMessage(message=message, event_type=EventType.CANCEL_ORDER.value)

    # 2. Payment
    pay_amount, pay_method = _detect_payment(text)
    if pay_amount is not None:
        return ParsedMessage(
            message=message,
            event_type=EventType.PAYMENT.value,
            payment_amount=pay_amount,
            payment_method=pay_method,
        )

    # 3. Repeat order request without items
    if re.search(r"\b(?:same\s+as\s+last\s+time|usual\s+order|repeat\s+(?:my\s+)?last\s+order)\b", lower):
        return ParsedMessage(
            message=message,
            event_type=EventType.REPEAT_ORDER_REQUEST.value,
            ambiguity_reasons=["Repeat order requested, but no prior customer history exists."],
        )

    # 4. Modification
    mod_product, mod_qty = _detect_modification(text)
    if mod_product is not None or re.search(r"\b(?:make\s+the|change\s+my|update\s+my)\b", lower):
        reasons = []
        if mod_product is None or mod_qty is None:
            reasons.append("Could not unambiguously identify item and new quantity for modification.")
        return ParsedMessage(
            message=message,
            event_type=EventType.MODIFY_ORDER.value,
            modify_target_product=mod_product,
            modify_new_quantity=mod_qty,
            ambiguity_reasons=reasons,
        )

    # 5. Extract items and order fields
    items, ambiguities = _extract_items(text)
    req_date = _extract_requested_date(text, message.received_date)
    req_time = _extract_requested_time(text)
    fulfilment, address = _extract_fulfilment(text)

    if items or ambiguities:
        return ParsedMessage(
            message=message,
            event_type=EventType.NEW_ORDER.value,
            items=items,
            requested_date=req_date,
            requested_time=req_time,
            fulfilment_type=fulfilment,
            delivery_address=address,
            ambiguity_reasons=ambiguities,
        )

    # 6. Inquiry (question without concrete items)
    if "?" in text or re.search(
        r"\b(?:do\s+you|can\s+you|gluten|sugar\s*free|vegan|menu|price|rates|available)\b",
        lower,
    ):
        return ParsedMessage(
            message=message,
            event_type=EventType.INQUIRY.value,
            inquiry_topic=text,
        )

    return ParsedMessage(
        message=message,
        event_type=EventType.UNKNOWN.value,
        ambiguity_reasons=["Message intent could not be determined automatically."],
    )
