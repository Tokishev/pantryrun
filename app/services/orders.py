"""Pricing a cart and placing an order.

place_order() is idempotent: one checkout token can only ever create one order, so a
double-clicked "Place order" or a retried request returns the order that already exists.
"""

from dataclasses import dataclass
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.analytics import events
from app.analytics.context import AmpIds
from app.analytics.outbox import enqueue
from app.models import CartItem, Customer, DeliverySlot, Discount, Order, OrderItem, utcnow
from app.services.cart import cart_lines, subtotal_cents
from app.services.discounts import active_discount, discount_cents
from app.services.segments import score_segments

FREE_DELIVERY_FROM_CENTS = 5000  # $50
DELIVERY_FEE_CENTS = 799  # $7.99


class CheckoutError(Exception):
    """Something the shopper can fix, shown back to them on the page."""


def delivery_fee_cents(subtotal: int) -> int:
    return 0 if subtotal >= FREE_DELIVERY_FROM_CENTS else DELIVERY_FEE_CENTS


@dataclass(frozen=True)
class Pricing:
    subtotal: int
    delivery_fee: int
    discount: Discount | None  # set only when the member's reward applies to this cart
    discount_amount: int
    total: int


def price_cart(db: Session, customer: Customer | None, lines: list[CartItem]) -> Pricing:
    """The one place prices are worked out, for the checkout pages and for the order."""
    subtotal = subtotal_cents(lines)
    fee = delivery_fee_cents(subtotal)
    reward = active_discount(db, customer) if customer else None
    amount = discount_cents(reward, lines, fee)
    return Pricing(
        subtotal=subtotal,
        delivery_fee=fee,
        discount=reward if amount else None,  # a reward that saves nothing stays unused
        discount_amount=amount,
        total=subtotal + fee - amount,
    )


def find_order(db: Session, checkout_token: str) -> Order | None:
    return db.scalar(select(Order).where(Order.checkout_token == checkout_token))


def place_order(
    db: Session,
    customer: Customer,
    cart_id: str,
    slot_id: int,
    checkout_token: str,
    delivery_address: str,
    today: date,
    amp: AmpIds,
) -> Order:
    """Returns the new order, or the existing one if this checkout token was already used."""
    existing = find_order(db, checkout_token)
    if existing is not None:
        return existing

    lines = cart_lines(db, cart_id)
    if not lines:
        raise CheckoutError("Your cart is empty.")
    slot = db.get(DeliverySlot, slot_id)
    if slot is None or slot.is_full or slot.slot_date < today:
        raise CheckoutError("That delivery slot is no longer available. Pick another one.")

    is_first_order = (
        db.scalar(select(func.count()).select_from(Order).where(Order.customer_id == customer.id))
        == 0
    )
    price = price_cart(db, customer, lines)
    order = Order(
        checkout_token=checkout_token,
        customer_id=customer.id,
        slot_id=slot.id,
        subtotal_cents=price.subtotal,
        delivery_fee_cents=price.delivery_fee,
        discount_id=price.discount.id if price.discount else None,
        discount_cents=price.discount_amount,
        total_cents=price.total,
        delivery_address=delivery_address,
        items=[
            OrderItem(
                product_id=line.product_id,
                quantity=line.quantity,
                unit_price_cents=line.product.price_cents,
            )
            for line in lines
        ],
    )
    db.add(order)
    slot.booked += 1
    for line in lines:
        db.delete(line)
    if price.discount:
        price.discount.redeemed_at = utcnow()

    try:
        db.flush()  # assigns order.id, which the events' insert_ids need
        # Re-score the member's segments including this order. The Identify goes first, so
        # Order Completed already carries the up-to-date segments in Amplitude.
        segments = score_segments(db, customer, amp, utcnow(), after_order=True)
        # The order, its items, the slot booking, the redeemed reward, the new segments and
        # all their events commit together.
        enqueue(db, segments.profile)
        enqueue(db, events.order_completed(order, customer, amp, is_first_order))
        if price.discount:
            enqueue(db, events.discount_redeemed(price.discount, order, customer, amp))
        if segments.change is not None:
            enqueue(db, segments.change)
        db.commit()
    except IntegrityError:
        # Two requests raced with the same token and the other one won: return its order.
        db.rollback()
        return find_order(db, checkout_token)
    return order
