"""Rewards: 10% off a later order, for members who rate their order 5 stars.

- issue_discount(): the post-order survey's 5-star step calls it (through analytics.js and
  POST /orders/<id>/reward). One reward per order; claiming again returns the same one.
  Guest orders never earn one (can_earn_reward).
- unused_discounts() / chosen_discount(): rewards never apply on their own. The member picks
  one on the checkout page, and place_order() redeems it (services/orders.py).
- discount_cents(): what a reward is worth on a given cart. New rewards are all "general"
  (10% off the order); the other categories are rewards issued before 6 December 2026, when
  each order's reward followed its basket. They still work until they're used.
"""

import secrets
import string
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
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
    Order,
)
from app.services import segments

PERCENT_OFF = 10
CODE_ALPHABET = string.ascii_uppercase + string.digits

# "general" is the 5-star reward. The rest are older rewards that can still be redeemed.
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


def can_earn_reward(order: Order, customer: Customer | None) -> bool:
    """Only a member's own orders can earn a reward; orders placed as a guest never do."""
    return customer is not None and order.customer_id == customer.id and not order.is_guest


def reward_for_order(db: Session, order: Order) -> Discount | None:
    return db.scalar(select(Discount).where(Discount.order_id == order.id))


def issue_discount(
    db: Session, customer: Customer, order: Order, amp: AmpIds, now: datetime
) -> Discount:
    """Idempotent per order: claiming the same order's reward again returns the first one."""
    existing = reward_for_order(db, order)
    if existing is not None:
        return existing

    discount = Discount(
        code=new_code(),
        customer_id=customer.id,
        order_id=order.id,
        category=segments.GENERAL,
        percent_off=PERCENT_OFF,
        source="survey",
        issued_at=now,
    )
    db.add(discount)
    try:
        db.flush()  # assigns discount.id for the event
    except IntegrityError:
        # A double click: the other request already issued this order's reward.
        db.rollback()
        return reward_for_order(db, order)
    enqueue(db, events.discount_issued(discount, customer, amp))
    db.commit()
    return discount


def unused_discounts(db: Session, customer: Customer) -> list[Discount]:
    """The member's rewards that can still be used, oldest first, for the checkout drop-down."""
    query = (
        select(Discount)
        .where(Discount.customer_id == customer.id, Discount.redeemed_at.is_(None))
        .order_by(Discount.issued_at)
    )
    return list(db.scalars(query))


def chosen_discount(db: Session, customer: Customer, discount_id: int | None) -> Discount | None:
    """The reward the member picked at checkout, if it's theirs and still unused."""
    discount = db.get(Discount, discount_id) if discount_id else None
    if discount is None or discount.customer_id != customer.id or discount.redeemed_at:
        return None
    return discount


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
