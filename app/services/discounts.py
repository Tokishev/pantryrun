"""Rewards for a later order. A member's order can earn two, each with its own code:

- Basket reward: every member order earns one, matched to what that order leans towards
  (segments.basket_affinity): 10% off organic produce, free delivery, and so on.
  place_order() issues it in the order's own transaction (issue_basket_reward).
- Survey reward: 10% off the whole order, for rating the order 5 stars. The survey's 5-star
  step claims it through analytics.js and POST /orders/<id>/reward (issue_survey_reward).

Each is issued at most once per order (unique order_id + source), so a double click returns
the same one. Guest orders earn neither (can_earn_reward).

Rewards never apply on their own: the member picks one from the checkout drop-down
(unused_discounts / chosen_discount), and place_order() redeems it. discount_cents() says
what a reward is worth on a given cart.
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
BASKET = "basket"
SURVEY = "survey"
CODE_ALPHABET = string.ascii_uppercase + string.digits

# One reward per segment, from the segment table; "general" is 10% off the whole order (the
# survey reward, and the basket reward when nothing in the basket counts towards a segment).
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


def reward_for_order(db: Session, order: Order, source: str) -> Discount | None:
    return db.scalar(
        select(Discount).where(Discount.order_id == order.id, Discount.source == source)
    )


def _new_discount(
    customer: Customer, order: Order, category: str, source: str, now: datetime
) -> Discount:
    # Store-brand and family rewards are a free item and free delivery, not a percentage.
    no_percent = (segments.STORE_BRAND_BUYER, segments.FAMILY_STOCKER)
    percent = 0 if category in no_percent else PERCENT_OFF
    return Discount(
        code=new_code(),
        customer_id=customer.id,
        order_id=order.id,
        category=category,
        percent_off=percent,
        source=source,
        issued_at=now,
    )


def issue_basket_reward(
    db: Session, customer: Customer, order: Order, amp: AmpIds, now: datetime
) -> Discount:
    """The reward for this order's basket. place_order() calls it before its commit, so the
    order, the reward and Discount Issued commit together; the order runs only once."""
    category = segments.basket_affinity(segments.as_placed(order))
    discount = _new_discount(customer, order, category, BASKET, now)
    db.add(discount)
    db.flush()  # assigns discount.id for the event
    enqueue(db, events.discount_issued(discount, customer, amp))
    return discount


def issue_survey_reward(
    db: Session, customer: Customer, order: Order, amp: AmpIds, now: datetime
) -> Discount:
    """10% off for a 5-star rating. Idempotent per order: claiming again returns the first."""
    existing = reward_for_order(db, order, SURVEY)
    if existing is not None:
        return existing

    discount = _new_discount(customer, order, segments.GENERAL, SURVEY, now)
    db.add(discount)
    try:
        db.flush()  # assigns discount.id for the event
    except IntegrityError:
        # A double click: the other request already issued this order's reward.
        db.rollback()
        return reward_for_order(db, order, SURVEY)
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
