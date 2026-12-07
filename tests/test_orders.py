"""place_order(): idempotent, and it writes exactly one Order Completed row with the order."""

from datetime import date, timedelta

import pytest
from sqlalchemy import func, select

from app.analytics.context import AmpIds
from app.auth import create_customer
from app.models import AnalyticsOutbox, CartItem, DeliverySlot, Order, Product
from app.services.orders import place_order
from scripts.seed import seed

AMP = AmpIds(device_id="browser-device-123", session_id=1_796_000_000_000)
TODAY = date(2026, 12, 4)


@pytest.fixture
def ready(session):
    """A seeded store, one member, and a cart with 2 salmon fillets."""
    seed(session, TODAY)
    customer = create_customer(session, "orders@example.test", "correct-horse-9")
    salmon = session.scalar(select(Product).where(Product.name == "Atlantic Salmon Fillet"))
    session.add(CartItem(cart_id="cart-1", product_id=salmon.id, quantity=2))
    slot = session.scalar(
        select(DeliverySlot).where(DeliverySlot.slot_date == TODAY + timedelta(days=1))
    )
    session.commit()
    return customer, slot


def order_now(session, customer, slot, token="token-1"):
    return place_order(
        session,
        customer=customer,
        cart_id="cart-1",
        slot_id=slot.id,
        checkout_token=token,
        delivery_address="1 Example Street",
        today=TODAY,
        amp=AMP,
    )


def outbox(session):
    return session.scalars(select(AnalyticsOutbox).order_by(AnalyticsOutbox.id)).all()


def test_an_order_writes_exactly_one_order_completed_row(session, ready):
    customer, slot = ready

    order = order_now(session, customer, slot)

    rows = [row for row in outbox(session) if row.event_type == "Order Completed"]
    assert len(rows) == 1
    row = rows[0]
    assert row.insert_id == f"order-completed-{order.id}"
    assert row.user_id == customer.loyalty_id
    assert (row.device_id, row.session_id) == (AMP.device_id, AMP.session_id)
    assert row.revenue == (2 * 1299 + 799) / 100
    assert row.event_properties["item_count"] == 2
    assert row.event_properties["is_first_order"] is True
    assert "1 Example Street" not in str(row.event_properties)  # no address in analytics


def test_segment_identify_is_sent_before_order_completed(session, ready):
    customer, slot = ready

    order_now(session, customer, slot)

    types = [row.event_type for row in outbox(session)]
    # 2 salmon: no segment change yet. The basket reward is issued with the order.
    assert types == ["$identify", "Order Completed", "Discount Issued"]
    identify = outbox(session)[0]
    assert identify.user_properties["set"]["orders_30d"] == 1  # counts this order


def test_double_submit_creates_one_order_and_one_set_of_events(session, ready):
    customer, slot = ready

    first = order_now(session, customer, slot)
    before = len(outbox(session))
    second = order_now(session, customer, slot)

    assert first.id == second.id
    assert session.scalar(select(func.count()).select_from(Order)) == 1
    assert len(outbox(session)) == before
