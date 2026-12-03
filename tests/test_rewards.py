"""Survey rewards: claiming is idempotent, the reward auto-applies at the next checkout,
redeeming marks it used, and both steps write their analytics events."""

from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.analytics.context import AmpIds
from app.auth import create_customer
from app.models import (
    AnalyticsOutbox,
    CartItem,
    DeliverySlot,
    Discount,
    Product,
    utcnow,
)
from app.services import segments
from app.services.discounts import discount_cents, issue_discount
from app.services.orders import place_order
from scripts.seed import seed
from tests.helpers import csrf_from, sign_up

AMP = AmpIds(device_id="browser-device-123", session_id=1_796_000_000_000)


@pytest.fixture
def member(session):
    seed(session, date.today())
    customer = create_customer(session, "rewards@example.test", "correct-horse-9")
    session.commit()
    return customer


def product(session, name):
    return session.scalar(select(Product).where(Product.name == name))


def fill_cart(session, cart_id, *names_and_quantities):
    for name, quantity in names_and_quantities:
        session.add(
            CartItem(cart_id=cart_id, product_id=product(session, name).id, quantity=quantity)
        )
    session.commit()


def buy(session, customer, cart_id, token):
    tomorrow = date.today() + timedelta(days=1)
    slot = session.scalar(select(DeliverySlot).where(DeliverySlot.slot_date == tomorrow))
    order, _ = place_order(
        session,
        customer=customer,
        cart_id=cart_id,
        slot_id=slot.id,
        checkout_token=token,
        delivery_address="1 Example Street",
        today=date.today(),
        amp=AMP,
    )
    return order


def outbox_types(session):
    return [row.event_type for row in session.scalars(select(AnalyticsOutbox))]


# --- Issuing ---------------------------------------------------------------------------------


def test_claiming_twice_returns_the_same_discount_and_one_event(session, member):
    first = issue_discount(session, member, AMP, utcnow())
    second = issue_discount(session, member, AMP, utcnow())

    assert first.id == second.id
    assert outbox_types(session) == ["Discount Issued"]
    issued = session.scalar(select(AnalyticsOutbox))
    assert issued.insert_id == f"discount-issued-{first.id}"
    assert issued.event_properties["category"] == segments.GENERAL


def test_a_new_discount_after_30_days(session, member):
    first = issue_discount(session, member, AMP, utcnow())
    later = issue_discount(session, member, AMP, utcnow() + timedelta(days=31))
    assert later.id != first.id


def test_reward_category_follows_top_affinity(session, member):
    fill_cart(session, "cart-a", ("Organic Bananas", 4))
    buy(session, member, "cart-a", "token-a")

    discount = issue_discount(session, member, AMP, utcnow())

    assert discount.category == segments.ORGANIC_BUYER
    assert discount.percent_off == 10


# --- What each reward is worth ---------------------------------------------------------------


def priced(session, category, delivery_fee, *names_and_quantities):
    fill_cart(session, "cart-price", *names_and_quantities)
    lines = session.scalars(select(CartItem).where(CartItem.cart_id == "cart-price")).all()
    return discount_cents(Discount(category=category), lines, delivery_fee)


def test_organic_reward_is_10_percent_of_organic_produce_only(session, member):
    # 2 x $4.99 organic apples = $9.98 -> 99 cents. The organic peanut butter isn't produce.
    amount = priced(
        session,
        segments.ORGANIC_BUYER,
        799,
        ("Organic Gala Apples", 2),
        ("Organic Peanut Butter", 1),
    )
    assert amount == 99


def test_store_brand_reward_makes_the_cheapest_essentials_item_free(session, member):
    amount = priced(
        session, segments.STORE_BRAND_BUYER, 799, ("Long Grain Rice", 1), ("Chickpeas", 2)
    )
    assert amount == 129  # one can of chickpeas


def test_family_reward_is_free_delivery(session, member):
    assert priced(session, segments.FAMILY_STOCKER, 799, ("Bagels", 1)) == 799


def test_reward_that_does_not_apply_is_worth_nothing(session, member):
    assert priced(session, segments.MEAT_SEAFOOD_LOVER, 799, ("Bagels", 1)) == 0


# --- Redeeming -------------------------------------------------------------------------------


def test_next_order_redeems_the_discount_and_records_it(session, member):
    discount = issue_discount(session, member, AMP, utcnow())  # general: 10% off
    fill_cart(session, "cart-b", ("Sourdough Loaf", 2))  # $10.98

    order = buy(session, member, "cart-b", "token-b")

    session.refresh(discount)
    assert discount.redeemed_at is not None
    assert order.discount_id == discount.id
    assert order.discount_cents == 109
    assert order.total_cents == 1098 + 799 - 109
    assert outbox_types(session)[-2:] == ["Order Completed", "Discount Redeemed"]
    redeemed = session.scalars(select(AnalyticsOutbox)).all()[-1]
    assert redeemed.event_properties == {
        "discount_id": discount.id,
        "order_id": order.id,
        "amount_off": 1.09,
    }


def test_a_used_discount_is_not_applied_again(session, member):
    issue_discount(session, member, AMP, utcnow())
    fill_cart(session, "cart-c", ("Bagels", 1))
    buy(session, member, "cart-c", "token-c")
    fill_cart(session, "cart-d", ("Bagels", 1))

    second = buy(session, member, "cart-d", "token-d")

    assert second.discount_id is None
    assert second.discount_cents == 0


def test_reward_that_does_not_apply_stays_unused(session, member):
    fill_cart(session, "cart-e", ("Atlantic Salmon Fillet", 1))
    buy(session, member, "cart-e", "token-e")
    fill_cart(session, "cart-f", ("Wild Shrimp", 1))
    buy(session, member, "cart-f", "token-f")  # two meat orders: meat_seafood_lover
    discount = issue_discount(session, member, AMP, utcnow())
    assert discount.category == segments.MEAT_SEAFOOD_LOVER
    fill_cart(session, "cart-g", ("Bagels", 1))

    order = buy(session, member, "cart-g", "token-g")

    session.refresh(discount)
    assert order.discount_id is None
    assert discount.redeemed_at is None


# --- The API the survey button calls ---------------------------------------------------------


def test_claim_api_needs_a_member(client):
    token = csrf_from(client.get("/signup").text)  # a guest page with a form
    response = client.post("/api/rewards/claim", headers={"X-CSRF-Token": token})
    assert response.status_code == 401


def test_claim_api_needs_the_csrf_header(client):
    sign_up(client, "api@example.test")
    assert client.post("/api/rewards/claim").status_code == 403


def test_claim_api_reports_a_used_reward(client, session):
    seed(session, date.today())
    sign_up(client, "used@example.test")
    headers = {"X-CSRF-Token": csrf_from(client.get("/").text)}
    first = client.post("/api/rewards/claim", headers=headers).json()
    assert first["used"] is False

    discount = session.scalar(select(Discount).where(Discount.code == first["code"]))
    discount.redeemed_at = utcnow()
    session.commit()

    again = client.post("/api/rewards/claim", headers=headers).json()
    assert again["code"] == first["code"]  # still one reward per 30 days
    assert again["used"] is True  # analytics.js shows "already used" instead of the code


def test_claim_api_returns_the_same_reward_twice(client, session):
    seed(session, date.today())
    sign_up(client, "api@example.test")
    headers = {
        "X-CSRF-Token": csrf_from(client.get("/").text),
        "X-Amp-Device-Id": "browser-device-123",
        "X-Amp-Session-Id": "1796000000000",
    }

    first = client.post("/api/rewards/claim", headers=headers).json()
    second = client.post("/api/rewards/claim", headers=headers).json()

    assert first == second
    assert first["description"] == "10% off your order"
    assert first["code"] in client.get("/rewards").text
    issued = session.scalars(select(AnalyticsOutbox)).all()[-1]
    assert issued.event_type == "Discount Issued"
    assert issued.device_id == "browser-device-123"  # from the fetch headers
