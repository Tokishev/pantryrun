"""Next-order rewards from the post-checkout survey.

- issue_discount(): one reward per customer per 30 days. Claiming again returns the same one.
  The reward's category is the customer's top_affinity segment.
- discount_cents(): what a reward is worth on a given cart. Each segment has its own reward.
- active_discount(): the unused reward that applies automatically at the next checkout.
place_order() redeems it (services/orders.py).
"""

import secrets
import string
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analytics import events
from app.analytics.context import AmpIds
from app.analytics.outbox import enqueue
from app.models import (
    MEAT_SEAFOOD,
    PLANT_PROTEIN,
    PRODUCE,
    STORE_BRAND,
    CartItem,
    Customer,
    Discount,
)
from app.services import segments

ONE_PER = timedelta(days=30)
PERCENT_OFF = 10
CODE_ALPHABET = string.ascii_uppercase + string.digits

# Rewards from the plan's segment table. "general" is for customers with no segment.
DESCRIPTIONS = {
    segments.ORGANIC_BUYER: "10% off organic produce",
    segments.MEAT_SEAFOOD_LOVER: "10% off the butcher counter",
    segments.PLANT_BASED: "10% off plant-based protein",
    segments.STORE_BRAND_BUYER: "a free PantryRun Essentials item",
    segments.FAMILY_STOCKER: "free delivery",
    segments.GENERAL: "10% off your order",
}


def describe(discount: Discount) -> str:
    return DESCRIPTIONS[discount.category]


def new_code() -> str:
    return "PR-" + "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))


def issue_discount(db: Session, customer: Customer, amp: AmpIds, now: datetime) -> Discount:
    """Idempotent: a reward issued in the last 30 days is returned instead of a new one."""
    recent = db.scalar(
        select(Discount)
        .where(Discount.customer_id == customer.id, Discount.issued_at >= now - ONE_PER)
        .order_by(Discount.issued_at.desc())
    )
    if recent is not None:
        return recent

    orders = segments.recent_orders(db, customer.id, now)
    category = segments.top_affinity(orders, segments.compute_segments(orders))
    percent = (
        0 if category in (segments.STORE_BRAND_BUYER, segments.FAMILY_STOCKER) else PERCENT_OFF
    )
    discount = Discount(
        code=new_code(),
        customer_id=customer.id,
        category=category,
        percent_off=percent,
        source="survey",
        issued_at=now,
    )
    db.add(discount)
    db.flush()  # assigns discount.id for the event
    enqueue(db, events.discount_issued(discount, customer, amp))
    db.commit()
    return discount


def active_discount(db: Session, customer: Customer) -> Discount | None:
    return db.scalar(
        select(Discount)
        .where(Discount.customer_id == customer.id, Discount.redeemed_at.is_(None))
        .order_by(Discount.issued_at)
    )


def _percent_of(lines: list[CartItem], wanted) -> int:
    eligible = sum(line.quantity * line.product.price_cents for line in lines if wanted(line))
    return eligible * PERCENT_OFF // 100


def discount_cents(discount: Discount | None, lines: list[CartItem], delivery_fee: int) -> int:
    """What this reward takes off this cart. 0 means it doesn't apply, so it isn't used up."""
    if discount is None:
        return 0
    category = discount.category
    if category == segments.ORGANIC_BUYER:
        return _percent_of(
            lines, lambda line: line.product.is_organic and line.product.category == PRODUCE
        )
    if category == segments.MEAT_SEAFOOD_LOVER:
        return _percent_of(lines, lambda line: line.product.category == MEAT_SEAFOOD)
    if category == segments.PLANT_BASED:
        return _percent_of(lines, lambda line: line.product.category == PLANT_PROTEIN)
    if category == segments.STORE_BRAND_BUYER:
        prices = [line.product.price_cents for line in lines if line.product.brand == STORE_BRAND]
        return min(prices) if prices else 0  # the cheapest Essentials item is free
    if category == segments.FAMILY_STOCKER:
        return delivery_fee
    return _percent_of(lines, lambda line: True)  # general: 10% off everything
