"""Loyalty segments: who a customer is, from their last 30 days of orders.

compute_segments() and top_affinity() are pure functions: plain data in, answers out, no
database or network. score_segments() reads orders, stores the result and builds the analytics
events; place_order() calls it in the order's own transaction, and the nightly job calls
refresh_segments(). The rules are documented in docs/SEGMENTS.md.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.analytics import events
from app.analytics.context import AmpIds
from app.analytics.outbox import enqueue
from app.models import (
    MEAT_SEAFOOD,
    PLANT_PROTEIN,
    STORE_BRAND,
    AnalyticsOutbox,
    Customer,
    CustomerSegment,
    Order,
    OrderItem,
)

WINDOW = timedelta(days=30)

# Segment names, in table order. Ties for top_affinity go to the earlier one.
ORGANIC_BUYER = "organic_buyer"
MEAT_SEAFOOD_LOVER = "meat_seafood_lover"
PLANT_BASED = "plant_based"
STORE_BRAND_BUYER = "store_brand_buyer"
FAMILY_STOCKER = "family_stocker"
SEGMENT_ORDER = [ORGANIC_BUYER, MEAT_SEAFOOD_LOVER, PLANT_BASED, STORE_BRAND_BUYER, FAMILY_STOCKER]
GENERAL = "general"  # top_affinity for customers with no segment

# Thresholds (see docs/SEGMENTS.md).
ORGANIC_SHARE = 0.30
MEAT_ORDERS = 2
PLANT_UNITS = 3
STORE_BRAND_UNITS = 2
FAMILY_ORDER_UNITS = 20
FAMILY_AVERAGE_BASKET_CENTS = 12_000


@dataclass(frozen=True)
class Line:
    category: str
    brand: str
    is_organic: bool
    quantity: int


@dataclass(frozen=True)
class PlacedOrder:
    subtotal_cents: int
    lines: tuple[Line, ...]

    @property
    def units(self) -> int:
        return sum(line.quantity for line in self.lines)


# --- Pure rules ----------------------------------------------------------------------------


def qualifying_units(orders: list[PlacedOrder]) -> dict[str, int]:
    """How many units count towards each segment. Used for the rules and for top_affinity."""
    lines = [line for order in orders for line in order.lines]
    return {
        ORGANIC_BUYER: sum(line.quantity for line in lines if line.is_organic),
        MEAT_SEAFOOD_LOVER: sum(line.quantity for line in lines if line.category == MEAT_SEAFOOD),
        PLANT_BASED: sum(line.quantity for line in lines if line.category == PLANT_PROTEIN),
        STORE_BRAND_BUYER: sum(line.quantity for line in lines if line.brand == STORE_BRAND),
        # Only the big shops count, so a single large order doesn't make every other
        # affinity lose.
        FAMILY_STOCKER: sum(o.units for o in orders if o.units >= FAMILY_ORDER_UNITS),
    }


def compute_segments(orders: list[PlacedOrder]) -> set[str]:
    """The five rules, over the orders given (the caller passes the last 30 days)."""
    if not orders:
        return set()
    units = qualifying_units(orders)
    total_units = sum(order.units for order in orders)
    meat_orders = sum(
        1 for order in orders if any(line.category == MEAT_SEAFOOD for line in order.lines)
    )
    average_basket = sum(order.subtotal_cents for order in orders) / len(orders)

    segments = set()
    if total_units and units[ORGANIC_BUYER] / total_units >= ORGANIC_SHARE:
        segments.add(ORGANIC_BUYER)
    if meat_orders >= MEAT_ORDERS:
        segments.add(MEAT_SEAFOOD_LOVER)
    if units[PLANT_BASED] >= PLANT_UNITS and units[MEAT_SEAFOOD_LOVER] == 0:
        segments.add(PLANT_BASED)
    if units[STORE_BRAND_BUYER] >= STORE_BRAND_UNITS:
        segments.add(STORE_BRAND_BUYER)
    big_order = any(order.units >= FAMILY_ORDER_UNITS for order in orders)
    if big_order or average_basket >= FAMILY_AVERAGE_BASKET_CENTS:
        segments.add(FAMILY_STOCKER)
    return segments


def basket_affinity(order: PlacedOrder) -> str:
    """What one order leans towards: the segment with the most qualifying units in it (ties go
    to the earlier segment), or "general" if nothing in it counts. Picks the basket reward."""
    units = qualifying_units([order])
    best = max(SEGMENT_ORDER, key=lambda name: (units[name], -SEGMENT_ORDER.index(name)))
    return best if units[best] else GENERAL


def top_affinity(orders: list[PlacedOrder], segments: set[str]) -> str:
    """The held segment with the most qualifying units; ties go to the earlier segment."""
    if not segments:
        return GENERAL
    units = qualifying_units(orders)
    held = [name for name in SEGMENT_ORDER if name in segments]
    return max(held, key=lambda name: (units[name], -SEGMENT_ORDER.index(name)))


# --- Database side -------------------------------------------------------------------------


def as_placed(order: Order) -> PlacedOrder:
    """An order as plain data for the rules."""
    return PlacedOrder(
        subtotal_cents=order.subtotal_cents,
        lines=tuple(
            Line(
                category=item.product.category,
                brand=item.product.brand,
                is_organic=item.product.is_organic,
                quantity=item.quantity,
            )
            for item in order.items
        ),
    )


def recent_orders(db: Session, customer_id: int, now: datetime) -> list[PlacedOrder]:
    """The customer's orders from the last 30 days, as plain data for the rules."""
    orders = db.scalars(
        select(Order)
        .where(Order.customer_id == customer_id, Order.created_at >= now - WINDOW)
        .options(selectinload(Order.items).selectinload(OrderItem.product))
    ).all()
    return [as_placed(order) for order in orders]


@dataclass(frozen=True)
class SegmentUpdate:
    """The result of re-scoring one customer: the events to send, not yet enqueued."""

    profile: AnalyticsOutbox | None  # Identify: segments, top_affinity, orders_30d
    change: AnalyticsOutbox | None  # Segments Updated, only when membership changed

    @property
    def changed(self) -> bool:
        return self.change is not None


def score_segments(
    db: Session, customer: Customer, amp: AmpIds, now: datetime, after_order: bool
) -> SegmentUpdate:
    """Re-score one customer in the caller's transaction. Doesn't commit or enqueue, so the
    caller decides the order of events (place_order() puts the Identify before Order Completed,
    so the order event already carries the member's up-to-date segments).

    An Identify is built when the segments changed or after an order (orders_30d changed).
    Segments Updated is built only when the segments changed.
    """
    orders = recent_orders(db, customer.id, now)
    new = compute_segments(orders)
    stored = db.scalars(select(CustomerSegment).where(CustomerSegment.customer_id == customer.id))
    old_rows = {row.segment: row for row in stored}
    old = set(old_rows)
    changed = new != old

    if changed:
        for name in old - new:
            db.delete(old_rows[name])
        for name in new - old:
            db.add(CustomerSegment(customer_id=customer.id, segment=name, computed_at=now))

    profile = None
    if changed or after_order:
        profile = events.segment_profile(
            customer,
            amp,
            segments=new,
            top_affinity=top_affinity(orders, new),
            orders_30d=len(orders),
        )
    change = None
    if changed:
        change = events.segments_updated(
            customer, amp, segments=new, added=new - old, removed=old - new
        )
    return SegmentUpdate(profile=profile, change=change)


def refresh_segments(
    db: Session, customer: Customer, amp: AmpIds, now: datetime, after_order: bool
) -> bool:
    """Re-score one customer and commit (used by the nightly job). Returns whether the
    segments changed."""
    update = score_segments(db, customer, amp, now, after_order)
    enqueue(db, *[row for row in (update.profile, update.change) if row is not None])
    db.commit()
    return update.changed
