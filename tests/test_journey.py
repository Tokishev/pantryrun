"""The shopping journey end to end: search, cart, checkout gate, slot, payment, confirmation."""

from datetime import date, timedelta

import pytest
from sqlalchemy import func, select

from app.models import CartItem, DeliverySlot, Order, Product
from scripts.seed import seed
from tests.helpers import csrf_from, sign_up

TEST_CARD = {"card_number": "4242 4242 4242 4242", "card_expiry": "12/30", "card_cvc": "123"}


@pytest.fixture
def shop(client, session):
    seed(session, date.today())
    return client


def product_id(session, name):
    return session.scalar(select(Product.id).where(Product.name == name))


def add(client, pid):
    token = csrf_from(client.get("/products").text)
    return client.post("/cart/add", data={"product_id": pid, "csrf_token": token})


def open_slot(session):
    tomorrow = date.today() + timedelta(days=1)
    return session.scalar(select(DeliverySlot).where(DeliverySlot.slot_date == tomorrow))


def choose_slot(client, slot_id):
    token = csrf_from(client.get("/checkout/delivery").text)
    return client.post(
        "/checkout/delivery",
        data={"slot_id": slot_id, "csrf_token": token},
        follow_redirects=False,
    )


def pay(client, card=TEST_CARD):
    page = client.get("/checkout/payment").text
    checkout_token = page.split('name="checkout_token" value="')[1].split('"')[0]
    data = {
        "csrf_token": csrf_from(page),
        "checkout_token": checkout_token,
        "delivery_address": "1 Example Street, Testville",
        **card,
    }
    return client.post("/checkout/place", data=data, follow_redirects=False), data


def test_search_finds_organic_products(shop):
    page = shop.get("/search", params={"q": "organic"}).text
    assert "Organic Bananas" in page
    assert "Chicken Breast" not in page


def test_anonymous_cart_survives_sign_up_and_checkout_is_gated(shop, session):
    add(shop, product_id(session, "Firm Tofu"))
    assert "Firm Tofu" in shop.get("/cart").text

    assert "Join PantryRun Perks" in shop.get("/checkout").text  # the gate
    sign_up(shop, "gate@example.test")

    checkout_page = shop.get("/checkout").text
    assert "Firm Tofu" in checkout_page
    assert "Choose a delivery slot" in checkout_page


def test_same_day_slots_are_full_and_refused(shop, session):
    add(shop, product_id(session, "Firm Tofu"))
    sign_up(shop, "slots@example.test")
    today_slot = session.scalar(select(DeliverySlot).where(DeliverySlot.slot_date == date.today()))

    page = shop.get("/checkout/delivery").text
    assert page.index("Same-day delivery") < page.index("Delivery fee")
    assert choose_slot(shop, today_slot.id).status_code == 400


def test_full_journey_places_one_order(shop, session):
    add(shop, product_id(session, "Atlantic Salmon Fillet"))
    add(shop, product_id(session, "Atlantic Salmon Fillet"))
    sign_up(shop, "buyer@example.test")
    slot = open_slot(session)
    assert choose_slot(shop, slot.id).status_code == 303

    response, _ = pay(shop)

    assert response.status_code == 303
    confirmation = shop.get(response.headers["location"]).text
    assert "your order is in" in confirmation
    assert "2 × Atlantic Salmon Fillet" in confirmation
    order = session.scalar(select(Order))
    assert order.subtotal_cents == 2 * 1299
    assert order.delivery_fee_cents == 799  # under $50
    assert session.scalar(select(func.count()).select_from(CartItem)) == 0
    session.refresh(slot)
    assert slot.booked == 1


def test_resubmitting_payment_does_not_create_a_second_order(shop, session):
    add(shop, product_id(session, "Firm Tofu"))
    sign_up(shop, "double@example.test")
    choose_slot(shop, open_slot(session).id)
    first, data = pay(shop)

    second = shop.post("/checkout/place", data=data, follow_redirects=False)

    assert second.headers["location"] == first.headers["location"]
    assert session.scalar(select(func.count()).select_from(Order)) == 1


def test_only_the_test_card_is_accepted(shop, session):
    add(shop, product_id(session, "Firm Tofu"))
    sign_up(shop, "card@example.test")
    choose_slot(shop, open_slot(session).id)

    response, _ = pay(shop, card={**TEST_CARD, "card_number": "5555 5555 5555 4444"})

    assert response.status_code == 400
    assert session.scalar(select(func.count()).select_from(Order)) == 0


def test_orders_are_private_to_their_customer(shop, session):
    add(shop, product_id(session, "Firm Tofu"))
    sign_up(shop, "owner@example.test")
    choose_slot(shop, open_slot(session).id)
    response, _ = pay(shop)
    order_url = response.headers["location"]

    shop.cookies.clear()
    sign_up(shop, "someone-else@example.test")
    assert shop.get(order_url).status_code == 404


def test_members_pages_send_guests_to_log_in(shop):
    response = shop.get("/rewards", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login?next=/rewards"
