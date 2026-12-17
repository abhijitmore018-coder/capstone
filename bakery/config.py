"""Single source of truth for Meera's Bakery OS business rules and constants."""

from decimal import Decimal
from enum import Enum


# Product names
PRODUCT_CHOCOLATE_TRUFFLE = "Chocolate truffle cake"
PRODUCT_RED_VELVET = "Red velvet cake"
PRODUCT_BROWNIE = "Brownie"
PRODUCT_CUPCAKE = "Cupcake"
PRODUCT_COOKIE_JAR = "Cookie jar"

CAKE_PRODUCTS = frozenset({PRODUCT_CHOCOLATE_TRUFFLE, PRODUCT_RED_VELVET})

# Pricing in INR (Decimal for exact arithmetic)
CAKE_BASE_PRICES_PER_KG: dict[str, Decimal] = {
    PRODUCT_CHOCOLATE_TRUFFLE: Decimal("800.00"),
    PRODUCT_RED_VELVET: Decimal("950.00"),
}
EGGLESS_SURCHARGE_PER_KG = Decimal("100.00")

UNIT_PRICES: dict[str, Decimal] = {
    PRODUCT_BROWNIE: Decimal("60.00"),
    PRODUCT_CUPCAKE: Decimal("50.00"),
    PRODUCT_COOKIE_JAR: Decimal("350.00"),
}

CUPCAKE_BOX_SIZE = 6
CUPCAKE_BOX_PRICE = Decimal("270.00")
CUPCAKE_SINGLE_PRICE = Decimal("50.00")

# Customer discounts (case-insensitive matching on normalized lowercase name)
REPEAT_DISCOUNT_CUSTOMERS = frozenset({"anjali", "farhan", "kavya"})
REPEAT_DISCOUNT_RATE = Decimal("0.10")

# Delivery rules
DELIVERY_FEE = Decimal("80.00")
FREE_DELIVERY_THRESHOLD = Decimal("1500.00")

# Scheduling & capacity rules
MIN_NOTICE_HOURS = 24
DAILY_CAKE_CAPACITY_KG = Decimal("4.0")
CAKE_WEIGHT_INCREMENT_KG = Decimal("0.5")

# Default scheduling assumption (explicitly documented in UI and planner)
BAKING_SCHEDULE_ASSUMPTION = (
    "Default scheduling assumption: all items are baked on their requested fulfilment date."
)


class EventType(str, Enum):
    NEW_ORDER = "NEW_ORDER"
    MODIFY_ORDER = "MODIFY_ORDER"
    CANCEL_ORDER = "CANCEL_ORDER"
    PAYMENT = "PAYMENT"
    INQUIRY = "INQUIRY"
    REPEAT_ORDER_REQUEST = "REPEAT_ORDER_REQUEST"
    DUPLICATE = "DUPLICATE"
    UNKNOWN = "UNKNOWN"


class OrderStatus(str, Enum):
    ACCEPTED = "Accepted"
    CANCELLED = "Cancelled"
    REJECTED = "Rejected"
    NEEDS_CLARIFICATION = "Needs clarification"
    NEEDS_CAPACITY_REVIEW = "Needs capacity review"


# Statuses excluded from active revenue and confirmed baking quantities (Rule 11)
INACTIVE_ORDER_STATUSES = frozenset({
    OrderStatus.CANCELLED.value,
    OrderStatus.REJECTED.value,
    OrderStatus.NEEDS_CLARIFICATION.value,
})

# Statuses that represent active/confirmed demand for baking & revenue
ACTIVE_CONFIRMED_STATUSES = frozenset({
    OrderStatus.ACCEPTED.value,
})
