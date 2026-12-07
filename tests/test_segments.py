"""Loyalty segments. The rules are tested below, at and above each threshold with plain
data, then the database side: storing segments and enqueuing the right analytics."""

from datetime import date, timedelta

from sqlalchemy import select

from app.analytics.context import AmpIds
from app.auth import create_customer
from app.models import (
    BAKERY,
    MEAT_SEAFOOD,
    PANTRY,
    PLANT_PROTEIN,
    PRODUCE,
    STORE_BRAND,
    AnalyticsOutbox,
    CustomerSegment,
    DeliverySlot,
    Order,
    OrderItem,
    Product,
    utcnow,
)
from app.services.segments import (
    FAMILY_STOCKER,
    GENERAL,
    MEAT_SEAFOOD_LOVER,
    ORGANIC_BUYER,
    PLANT_BASED,
    STORE_BRAND_BUYER,
    Line,
    PlacedOrder,
    compute_segments,
    refresh_segments,
    top_affinity,
)
from scripts.seed import seed
from tests.helpers import csrf_from, sign_up


def line(category=BAKERY, brand="Hearth Bakery", organic=False, quantity=1):
    return Line(category=category, brand=brand, is_organic=organic, quantity=quantity)


def order(*lines, subtotal_cents=1000):
    return PlacedOrder(subtotal_cents=subtotal_cents, lines=tuple(lines))


# --- organic_buyer: at least 30% of units organic --------------------------------------------


def test_organic_below_at_and_above_30_percent():
    def share(organic_units):
        return [order(line(PRODUCE, organic=True, quantity=organic_units),
                      line(BAKERY, quantity=10 - organic_units))]  # fmt: skip

    assert ORGANIC_BUYER not in compute_segments(share(2))  # 20%
    assert ORGANIC_BUYER in compute_segments(share(3))  # 30%
    assert ORGANIC_BUYER in compute_segments(share(4))  # 40%


# --- meat_seafood_lover: meat or seafood in at least 2 orders --------------------------------


def test_meat_below_at_and_above_two_orders():
    def orders_with_meat(count):
        return [order(line(MEAT_SEAFOOD)) for _ in range(count)] + [order(line(BAKERY))]

    assert MEAT_SEAFOOD_LOVER not in compute_segments(orders_with_meat(1))
    assert MEAT_SEAFOOD_LOVER in compute_segments(orders_with_meat(2))
    assert MEAT_SEAFOOD_LOVER in compute_segments(orders_with_meat(3))


def test_many_meat_units_in_one_order_is_still_one_order():
    assert MEAT_SEAFOOD_LOVER not in compute_segments([order(line(MEAT_SEAFOOD, quantity=5))])


# --- plant_based: at least 3 plant-protein units and no meat or seafood ----------------------


def test_plant_below_at_and_above_three_units():
    def plant(units):
        return [order(line(PLANT_PROTEIN, quantity=units))]

    assert PLANT_BASED not in compute_segments(plant(2))
    assert PLANT_BASED in compute_segments(plant(3))
    assert PLANT_BASED in compute_segments(plant(4))


def test_any_meat_rules_out_plant_based():
    orders = [order(line(PLANT_PROTEIN, quantity=5)), order(line(MEAT_SEAFOOD))]
    assert PLANT_BASED not in compute_segments(orders)


# --- store_brand_buyer: at least 2 units of PantryRun Essentials -----------------------------


def test_store_brand_below_at_and_above_two_units():
    def essentials(units):
        return [order(line(PANTRY, brand=STORE_BRAND, quantity=units))]

    assert STORE_BRAND_BUYER not in compute_segments(essentials(1))
    assert STORE_BRAND_BUYER in compute_segments(essentials(2))
    assert STORE_BRAND_BUYER in compute_segments(essentials(3))


# --- family_stocker: one order of 20+ units, or an average basket of $120+ -------------------


def test_family_order_size_below_at_and_above_20_units():
    assert FAMILY_STOCKER not in compute_segments([order(line(quantity=19))])
    assert FAMILY_STOCKER in compute_segments([order(line(quantity=20))])
    assert FAMILY_STOCKER in compute_segments([order(line(quantity=21))])


def test_family_average_basket_below_at_and_above_120_dollars():
    def baskets(*subtotals):
        return [order(line(), subtotal_cents=cents) for cents in subtotals]

    assert FAMILY_STOCKER not in compute_segments(baskets(11_000, 12_998))  # $119.99 average
    assert FAMILY_STOCKER in compute_segments(baskets(12_000, 12_000))  # $120.00
    assert FAMILY_STOCKER in compute_segments(baskets(20_000, 5_000))  # $125.00


# --- No orders, several segments, top_affinity ---------------------------------------------


def test_no_orders_means_no_segments_and_general_affinity():
    assert compute_segments([]) == set()
    assert top_affinity([], set()) == GENERAL


def test_a_customer_can_hold_several_segments():
    orders = [
        order(line(PRODUCE, organic=True, quantity=4), line(PANTRY, brand=STORE_BRAND, quantity=2))
    ]
    assert compute_segments(orders) == {ORGANIC_BUYER, STORE_BRAND_BUYER}


def test_top_affinity_is_the_segment_with_most_units():
    orders = [
        order(line(PRODUCE, organic=True, quantity=3), line(PANTRY, brand=STORE_BRAND, quantity=5))
    ]
    segments = compute_segments(orders)
    assert top_affinity(orders, segments) == STORE_BRAND_BUYER


def test_top_affinity_ties_go_to_the_earlier_segment():
    orders = [
        order(line(PRODUCE, organic=True, quantity=3), line(PANTRY, brand=STORE_BRAND, quantity=3))
    ]
    segments = compute_segments(orders)
    assert top_affinity(orders, segments) == ORGANIC_BUYER  # listed first in the table


# --- Database side -------------------------------------------------------------------------

AMP = AmpIds(device_id="browser-device-123", session_id=1_796_000_000_000)


def place(session, customer, product_name, quantity, days_ago=0):
    product = session.scalar(select(Product).where(Product.name == product_name))
    created = utcnow() - timedelta(days=days_ago)
    session.add(
        Order(
            checkout_token=f"token-{product_name}-{days_ago}-{quantity}",
            customer_id=customer.id,
            slot_id=1,
            subtotal_cents=product.price_cents * quantity,
            delivery_fee_cents=0,
            total_cents=product.price_cents * quantity,
            delivery_address="1 Example Street",
            created_at=created,
            items=[
                OrderItem(
                    product_id=product.id, quantity=quantity, unit_price_cents=product.price_cents
                )
            ],
        )
    )
    session.commit()


def segment_names(session, customer):
    rows = session.scalars(
        select(CustomerSegment).where(CustomerSegment.customer_id == customer.id)
    )
    return {row.segment for row in rows}


def outbox_types(session):
    return [row.event_type for row in session.scalars(select(AnalyticsOutbox))]


def make_customer(session):
    seed(session, date.today())
    customer = create_customer(session, "segments@example.test", "correct-horse-9")
    session.commit()
    return customer


def test_refresh_stores_segments_and_enqueues_identify_then_segments_updated(session):
    customer = make_customer(session)
    place(session, customer, "Organic Bananas", 3)

    assert refresh_segments(session, customer, AMP, utcnow(), after_order=True)

    assert segment_names(session, customer) == {ORGANIC_BUYER}
    identify, updated = session.scalars(select(AnalyticsOutbox)).all()
    assert identify.event_type == "$identify"
    assert identify.user_properties == {
        "set": {"segments": [ORGANIC_BUYER], "top_affinity": ORGANIC_BUYER, "orders_30d": 1}
    }
    assert updated.event_type == "Segments Updated"
    assert updated.event_properties == {
        "segments": [ORGANIC_BUYER],
        "segments_added": [ORGANIC_BUYER],
        "segments_removed": [],
    }
    assert (updated.user_id, updated.device_id) == (customer.loyalty_id, AMP.device_id)


def test_nightly_run_with_no_change_enqueues_nothing(session):
    customer = make_customer(session)
    place(session, customer, "Organic Bananas", 3)
    refresh_segments(session, customer, AMP, utcnow(), after_order=True)
    before = len(outbox_types(session))

    assert not refresh_segments(session, customer, AmpIds(), utcnow(), after_order=False)

    assert len(outbox_types(session)) == before


def test_segments_expire_after_30_days(session):
    customer = make_customer(session)
    place(session, customer, "Organic Bananas", 3, days_ago=29)
    refresh_segments(session, customer, AMP, utcnow(), after_order=True)
    assert segment_names(session, customer) == {ORGANIC_BUYER}

    # The nightly job, two days later: the order is now 31 days old.
    assert refresh_segments(session, customer, AmpIds(), utcnow() + timedelta(days=2), False)

    assert segment_names(session, customer) == set()
    assert outbox_types(session)[-1] == "Segments Updated"
    assert session.scalars(select(AnalyticsOutbox)).all()[-1].event_properties[
        "segments_removed"
    ] == [ORGANIC_BUYER]


def test_checkout_scores_segments_in_the_order_transaction(client, session):
    seed(session, date.today())
    sign_up(client, "checkout-segments@example.test")
    tempeh = session.scalar(select(Product).where(Product.name == "Organic Tempeh"))
    for _ in range(3):
        token = csrf_from(client.get("/products").text)
        client.post("/cart/add", data={"product_id": tempeh.id, "csrf_token": token})
    tomorrow = date.today() + timedelta(days=1)
    slot = session.scalar(select(DeliverySlot).where(DeliverySlot.slot_date == tomorrow))
    page = client.get("/checkout/delivery").text
    client.post("/checkout/delivery", data={"slot_id": slot.id, "csrf_token": csrf_from(page)})
    page = client.get("/checkout/payment").text
    client.post(
        "/checkout/place",
        data={
            "csrf_token": csrf_from(page),
            "checkout_token": page.split('name="checkout_token" value="')[1].split('"')[0],
            "delivery_address": "1 Example Street",
            "card_number": "4242424242424242",
            "card_expiry": "12/30",
            "card_cvc": "123",
        },
    )

    session.expire_all()
    names = {row.segment for row in session.scalars(select(CustomerSegment))}
    assert names == {ORGANIC_BUYER, PLANT_BASED}
    assert outbox_types(session)[-4:] == [
        "$identify",
        "Order Completed",
        "Discount Issued",  # the order's basket reward
        "Segments Updated",
    ]
