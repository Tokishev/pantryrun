"""Database tables for PantryRun, one class per table.

Money is stored as whole cents (integers) so totals never pick up rounding errors.
"""

from datetime import UTC, date, datetime

from sqlalchemy import JSON, BigInteger, ForeignKey, String, UniqueConstraint, false
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# Catalog categories. The segment rules in services/segments.py refer to these by name.
PRODUCE = "Produce"
MEAT_SEAFOOD = "Meat and Seafood"
PLANT_PROTEIN = "Plant Protein"
PANTRY = "Pantry"
BAKERY = "Bakery"
CATEGORIES = [PRODUCE, MEAT_SEAFOOD, PLANT_PROTEIN, PANTRY, BAKERY]

# PantryRun's own label. Buying it puts a customer in the store_brand_buyer segment.
STORE_BRAND = "PantryRun Essentials"


def utcnow() -> datetime:
    """Current UTC time without a timezone attached. SQLite stores no timezone, so every
    timestamp in the database is naive UTC and comparisons between them stay correct."""
    return datetime.now(UTC).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Customer(Base):
    """A PantryRun Perks member. loyalty_id is the Amplitude user ID; email never leaves the app."""

    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(primary_key=True)
    loyalty_id: Mapped[str] = mapped_column(String(15), unique=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    holdout_group: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class Product(Base):
    __tablename__ = "products"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    category: Mapped[str] = mapped_column(String(40))
    brand: Mapped[str] = mapped_column(String(60))
    price_cents: Mapped[int]
    is_organic: Mapped[bool] = mapped_column(default=False)


class CartItem(Base):
    """One product line in a cart. cart_id comes from the visitor's session cookie, so an
    anonymous cart survives sign-up."""

    __tablename__ = "cart_items"
    __table_args__ = (UniqueConstraint("cart_id", "product_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    cart_id: Mapped[str] = mapped_column(String(64), index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    quantity: Mapped[int] = mapped_column(default=1)

    product: Mapped[Product] = relationship()


class DeliverySlot(Base):
    __tablename__ = "delivery_slots"
    __table_args__ = (UniqueConstraint("slot_date", "slot_window"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    slot_date: Mapped[date]
    slot_window: Mapped[str] = mapped_column(String(20))  # e.g. "09:00-11:00"
    capacity: Mapped[int]
    booked: Mapped[int] = mapped_column(default=0)

    @property
    def is_full(self) -> bool:
        return self.booked >= self.capacity


class Discount(Base):
    """A reward a member's order earned, for a later order (services/discounts.py)."""

    __tablename__ = "discounts"
    # At most one reward of each source per order, so a double click can't make two.
    __table_args__ = (UniqueConstraint("order_id", "source", name="uq_discounts_order_source"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    # The order that earned it. Empty on rewards issued before 6 December 2026.
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"))
    category: Mapped[str] = mapped_column(String(40))  # a segment, or "general"
    percent_off: Mapped[int]
    source: Mapped[str] = mapped_column(String(40))  # "basket" or "survey"
    issued_at: Mapped[datetime] = mapped_column(default=utcnow)
    redeemed_at: Mapped[datetime | None]


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(primary_key=True)
    # One token per cart. Unique, so a double-clicked "Place order" can't create two orders.
    checkout_token: Mapped[str] = mapped_column(String(64), unique=True)
    # Empty for a guest's order until they join or log in on the same browser.
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id"))
    # Placed without an account. Guest orders never earn a reward, even after they're attached.
    is_guest: Mapped[bool] = mapped_column(default=False, server_default=false())
    slot_id: Mapped[int] = mapped_column(ForeignKey("delivery_slots.id"))
    discount_id: Mapped[int | None] = mapped_column(ForeignKey("discounts.id"))
    subtotal_cents: Mapped[int]
    delivery_fee_cents: Mapped[int]
    discount_cents: Mapped[int] = mapped_column(default=0)
    total_cents: Mapped[int]
    delivery_address: Mapped[str] = mapped_column(String(200))  # fake test data only
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

    items: Mapped[list["OrderItem"]] = relationship(back_populates="order")


class OrderItem(Base):
    __tablename__ = "order_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    quantity: Mapped[int]
    unit_price_cents: Mapped[int]  # price at the time of the order

    order: Mapped[Order] = relationship(back_populates="items")
    product: Mapped[Product] = relationship()


class CustomerSegment(Base):
    """A loyalty segment a customer currently holds. A customer can hold several."""

    __tablename__ = "customer_segments"
    __table_args__ = (UniqueConstraint("customer_id", "segment"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    segment: Mapped[str] = mapped_column(String(40))
    computed_at: Mapped[datetime] = mapped_column(default=utcnow)


class AnalyticsOutbox(Base):
    """An Amplitude event waiting to be sent. Written in the same transaction as the business
    change it describes, so neither can exist without the other."""

    __tablename__ = "analytics_outbox"

    id: Mapped[int] = mapped_column(primary_key=True)
    insert_id: Mapped[str] = mapped_column(String(100), unique=True)  # Amplitude dedupe key
    event_type: Mapped[str] = mapped_column(String(60))  # an event name, or "$identify"
    user_id: Mapped[str | None] = mapped_column(String(15))
    device_id: Mapped[str | None] = mapped_column(String(100))
    session_id: Mapped[int | None] = mapped_column(BigInteger)  # ms timestamp from the browser
    event_properties: Mapped[dict] = mapped_column(JSON, default=dict)
    # For "$identify" rows: {"set": {...}, "set_once": {...}}.
    user_properties: Mapped[dict] = mapped_column(JSON, default=dict)
    revenue: Mapped[float | None]  # dollars; Amplitude's revenue charts read this field
    # pending -> sending (handed to the SDK) -> sent, or back to pending to retry, or failed.
    status: Mapped[str] = mapped_column(String(10), default="pending", index=True)
    attempts: Mapped[int] = mapped_column(default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(default=utcnow)
    last_error: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    sent_at: Mapped[datetime | None]
