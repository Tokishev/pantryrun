"""The shopping journey end to end: search, cart, checkout (as a guest or member), slot,
payment, confirmation."""

from datetime import date, timedelta

import pytest
from sqlalchemy import func, select

from app.models import CartItem, DeliverySlot, Order, Product
from app.routes.checkout import TEST_CARD_NUMBERS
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


def test_guests_check_out_and_their_cart_survives_sign_up(shop, session):
    add(shop, product_id(session, "Firm Tofu"))
    assert "Firm Tofu" in shop.get("/cart").text

    guest_page = shop.get("/checkout").text  # no gate: guests go straight to a slot
    assert "Checking out as a guest" in guest_page
    assert "Choose a delivery slot" in guest_page
    assert shop.get("/checkout/delivery").status_code == 200
    sign_up(shop, "cart-kept@example.test")

    checkout_page = shop.get("/checkout").text
    assert "Firm Tofu" in checkout_page
    assert "Checking out as a guest" not in checkout_page


def test_same_day_slots_are_full_and_refused(shop, session):
    add(shop, product_id(session, "Firm Tofu"))
    sign_up(shop, "slots@example.test")
    today_slot = session.scalar(select(DeliverySlot).where(DeliverySlot.slot_date == date.today()))

    page = shop.get("/checkout/delivery").text
    # Today has the same heading format as every other day, and its full slots say so.
    assert f"<h2>{date.today().strftime('%A %d %B')}</h2>" in page
    assert "Same-day delivery" not in page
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
    assert "0 items in cart" in confirmation  # the header badge resets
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

    response, _ = pay(shop, card={**TEST_CARD, "card_number": "1234 5678 9012 3456"})

    assert response.status_code == 400
    assert session.scalar(select(func.count()).select_from(Order)) == 0


def test_payment_form_comes_pre_filled_with_test_details(shop, session):
    add(shop, product_id(session, "Firm Tofu"))
    sign_up(shop, "prefill@example.test")
    choose_slot(shop, open_slot(session).id)
    page = shop.get("/checkout/payment").text

    def value_of(name):
        return page.split(f'name="{name}"')[1].split('value="')[1].split('"')[0]

    assert value_of("card_number").replace(" ", "") in TEST_CARD_NUMBERS
    assert value_of("card_expiry") == "12/30"
    assert value_of("delivery_address")  # a made-up address

    # Placing the order with exactly what was pre-filled works.
    data = {
        name: value_of(name)
        for name in ("delivery_address", "card_number", "card_expiry", "card_cvc")
    }
    data["checkout_token"] = value_of("checkout_token")
    data["csrf_token"] = csrf_from(page)
    response = shop.post("/checkout/place", data=data, follow_redirects=False)
    assert response.status_code == 303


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
